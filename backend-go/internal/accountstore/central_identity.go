package accountstore

import (
	"context"
	"errors"
	"time"

	"github.com/evilsysadmin/chess-studio/backend-go/internal/identityauth"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
	"go.mongodb.org/mongo-driver/v2/mongo/readconcern"
	"go.mongodb.org/mongo-driver/v2/mongo/readpref"
	"go.mongodb.org/mongo-driver/v2/mongo/writeconcern"
)

var (
	ErrIdentityNamespaceConflict    = errors.New("central Identity namespace ownership conflict")
	ErrIdentityNamespaceUnavailable = errors.New("central Identity namespace unavailable")
)

const stagingIdentityDatabase = "chess_study_staging"

func (s *Store) isStagingIdentityStore() bool {
	return s != nil && s.users != nil && s.users.Database().Name() == stagingIdentityDatabase
}

var identityProfileProjection = bson.M{
	"_id": 1, "sso": 1, "sso_issuer": 1, "sso_subject": 1,
	"password_hash": 1, "session_version": 1, "email": 1,
}

func (s *Store) identityUsers() *mongo.Collection {
	// Profile ownership is read from the primary with majority durability.
	// Keep the existing Chess store and legacy account settings unchanged.
	return s.users.Database().Collection(s.users.Name(), options.Collection().
		SetReadPreference(readpref.Primary()).
		SetReadConcern(readconcern.Majority()).
		SetWriteConcern(writeconcern.Majority()))
}

func validIdentityProfile(row bson.M, key, subject string) bool {
	// Check BSON types, not coercions. A password/recovery-bearing legacy
	// document or mismatched binding must never be adopted by a central login.
	sso, ssoOK := row["sso"].(bool)
	password, passwordOK := row["password_hash"].(string)
	version, versionOK := bsonInteger(row["session_version"])
	_, hasEmail := row["email"]
	return row["_id"] == key && ssoOK && sso && row["sso_issuer"] == identityauth.Issuer &&
		row["sso_subject"] == subject && passwordOK && password == "" &&
		versionOK && row["session_version"] != nil && version == 0 && !hasEmail
}

// CheckIdentityNamespace is an offline/runtime-preflight primitive; nothing
// calls it on startup yet. It never writes, renames or reserves an account.
// Refuse the entire staging activation on any legacy/corrupt reservation.
func (s *Store) CheckIdentityNamespace(ctx context.Context) error {
	if !s.isStagingIdentityStore() {
		return ErrIdentityNamespaceUnavailable
	}
	return s.checkIdentityNamespace(ctx)
}

func (s *Store) checkIdentityNamespace(ctx context.Context) error {
	if s == nil || s.users == nil || ctx == nil || ctx.Err() != nil {
		return ErrIdentityNamespaceUnavailable
	}
	queryCtx, cancel := context.WithTimeout(ctx, s.timeout)
	defer cancel()
	cursor, err := s.identityUsers().Find(queryCtx, bson.M{"$or": bson.A{
		bson.M{"_id": bson.Regex{Pattern: "^shadowops:", Options: "i"}},
		bson.M{"sso_issuer": identityauth.Issuer},
	}}, options.Find().SetProjection(identityProfileProjection))
	if err != nil {
		return ErrIdentityNamespaceUnavailable
	}
	defer cursor.Close(queryCtx)
	for cursor.Next(queryCtx) {
		var row bson.M
		if err := cursor.Decode(&row); err != nil {
			return ErrIdentityNamespaceConflict
		}
		key, _ := row["_id"].(string)
		subject, ok := identityauth.SubjectForProfileKey(key)
		if !ok || !validIdentityProfile(row, key, subject) {
			return ErrIdentityNamespaceConflict
		}
	}
	if cursor.Err() != nil {
		return ErrIdentityNamespaceUnavailable
	}
	return nil
}

// EnsureIdentityUser is an unwired staging-only consumer primitive. The
// verifier must consult Identity signature AND live freshness on every call;
// a decoded UUID, username or provider-selection flag cannot create a profile.
// No caller may wire this into the legacy JWT issuer. Before runtime activation
// reserve the namespace in all legacy paths, reject legacy tokens for it,
// guard admin grants, and run CheckIdentityNamespace.
func (s *Store) EnsureIdentityUser(ctx context.Context, verifier *identityauth.Verifier, token string, now time.Time) (string, error) {
	if verifier == nil {
		return "", identityauth.ErrInvalid
	}
	if !s.isStagingIdentityStore() {
		return "", ErrIdentityNamespaceUnavailable
	}
	claims, err := verifier.Verify(ctx, token, now)
	if err != nil {
		return "", err
	}
	return s.ensureIdentityProfile(ctx, claims.Subject, now)
}

// The only production caller is EnsureIdentityUser after live verification.
// The internal split lets the Mongo fixture exercise concurrency/collisions
// independently of the already-tested TLS verifier.
func (s *Store) ensureIdentityProfile(ctx context.Context, subject string, now time.Time) (string, error) {
	key, ok := identityauth.ProfileKey(subject)
	if !ok {
		return "", identityauth.ErrInvalid
	}
	if s == nil || s.users == nil || ctx == nil || ctx.Err() != nil {
		return "", ErrIdentityNamespaceUnavailable
	}
	queryCtx, cancel := context.WithTimeout(ctx, s.timeout)
	defer cancel()
	users := s.identityUsers()
	probe := func() (bool, error) {
		var row bson.M
		err := users.FindOne(queryCtx, bson.M{"_id": key}, options.FindOne().SetProjection(identityProfileProjection)).Decode(&row)
		if errors.Is(err, mongo.ErrNoDocuments) {
			return false, nil
		}
		if err != nil {
			return false, ErrIdentityNamespaceUnavailable
		}
		if !validIdentityProfile(row, key, subject) {
			return false, ErrIdentityNamespaceConflict
		}
		return true, nil
	}
	if exists, err := probe(); err != nil {
		return "", err
	} else if exists {
		return key, nil
	}
	created := now.UTC().Format("2006-01-02T15:04:05.000000+00:00")
	_, err := users.InsertOne(queryCtx, bson.D{
		{Key: "_id", Value: key},
		{Key: "sso", Value: true},
		{Key: "sso_issuer", Value: identityauth.Issuer},
		{Key: "sso_subject", Value: subject},
		{Key: "password_hash", Value: ""},
		{Key: "session_version", Value: int32(0)},
		{Key: "created_at", Value: created},
		{Key: "last_activity", Value: created},
	})
	if err != nil && !mongo.IsDuplicateKeyError(err) {
		return "", ErrIdentityNamespaceUnavailable
	}
	// A concurrent creator may have won the unique _id race, including a
	// legacy reservation. Re-read the exact immutable binding, never upsert or
	// overwrite anything. Also confirm our own successful insert is readable.
	if exists, err := probe(); err != nil {
		return "", err
	} else if !exists {
		return "", ErrIdentityNamespaceUnavailable
	}
	return key, nil
}
