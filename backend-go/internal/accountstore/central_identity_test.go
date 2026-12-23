package accountstore

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"os"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/evilsysadmin/chess-studio/backend-go/internal/identityauth"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

func TestCentralIdentityProfileRequiresLiveVerifier(t *testing.T) {
	var store *Store
	if key, err := store.EnsureIdentityUser(t.Context(), nil, "unverified", time.Now()); key != "" || !errors.Is(err, identityauth.ErrInvalid) {
		t.Fatal("missing verifier accepted", err)
	}
}

func TestCentralIdentityProfileOnMongo(t *testing.T) {
	uri := strings.TrimSpace(os.Getenv("PVP_MONGO_TEST_URL"))
	if uri == "" {
		if os.Getenv("PVP_MONGO_TEST_REQUIRED") == "1" {
			t.Fatal("PVP_MONGO_TEST_REQUIRED=1 but PVP_MONGO_TEST_URL is empty")
		}
		t.Skip("disposable Mongo integration fixture not configured")
	}
	if uri != "mongodb://localhost:27017" && uri != "mongodb://127.0.0.1:27017" {
		t.Fatal("refusing non-local Mongo fixture")
	}
	client, err := mongo.Connect(options.Client().ApplyURI(uri).SetServerSelectionTimeout(5 * time.Second))
	if err != nil {
		t.Fatal(err)
	}
	suffix := make([]byte, 8)
	if _, err := rand.Read(suffix); err != nil {
		t.Fatal(err)
	}
	db := client.Database("chess_central_identity_it_" + hex.EncodeToString(suffix))
	t.Cleanup(func() {
		ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		_ = db.Drop(ctx)
		_ = client.Disconnect(ctx)
	})
	ctx, cancel := context.WithTimeout(t.Context(), 30*time.Second)
	defer cancel()
	users := db.Collection("users")
	store := New(db, 3*time.Second)
	// Public entry points are fenced to the exact staging DB even if a
	// staging verifier is accidentally passed to another store.
	if err := store.CheckIdentityNamespace(ctx); !errors.Is(err, ErrIdentityNamespaceUnavailable) {
		t.Fatal("foreign database passed public preflight", err)
	}
	if got, err := store.EnsureIdentityUser(ctx, new(identityauth.Verifier), "unverified", time.Now()); got != "" || !errors.Is(err, ErrIdentityNamespaceUnavailable) {
		t.Fatal("foreign database reached public identity entry", err)
	}
	if err := store.checkIdentityNamespace(ctx); err != nil {
		t.Fatal("empty namespace rejected", err)
	}
	const subject = "11111111-1111-4111-8111-111111111111"
	const other = "22222222-2222-4222-8222-222222222222"
	key, _ := identityauth.ProfileKey(subject)
	otherKey, _ := identityauth.ProfileKey(other)
	if _, err := users.InsertMany(ctx, []any{
		bson.M{"_id": "alice", "password_hash": "legacy", "saved_marker": "keep"},
		bson.M{"_id": key, "password_hash": "reserved", "saved_marker": "collision"},
	}); err != nil {
		t.Fatal(err)
	}
	if err := store.checkIdentityNamespace(ctx); !errors.Is(err, ErrIdentityNamespaceConflict) {
		t.Fatal("reserved legacy key accepted", err)
	}
	if got, err := store.ensureIdentityProfile(ctx, subject, time.Now()); got != "" || !errors.Is(err, ErrIdentityNamespaceConflict) {
		t.Fatal("adopted existing legacy owner", err)
	}
	var row bson.M
	if err := users.FindOne(ctx, bson.M{"_id": key}).Decode(&row); err != nil || row["password_hash"] != "reserved" || row["saved_marker"] != "collision" || row["sso_issuer"] != nil {
		t.Fatal("legacy collision was mutated", err)
	}
	// A different verified subject has its own new passwordless profile.
	// Exercise deterministic insert/duplicate-read behaviour on Mongo itself.
	var group sync.WaitGroup
	for range 12 {
		group.Go(func() {
			if got, err := store.ensureIdentityProfile(ctx, other, time.Now()); err != nil || got != otherKey {
				t.Errorf("concurrent profile initialization failed: %v", err)
			}
		})
	}
	group.Wait()
	if count, err := users.CountDocuments(ctx, bson.D{}); err != nil || count != 3 {
		t.Fatal("profile initialization duplicated an account", count, err)
	}
	row = nil
	if err := users.FindOne(ctx, bson.M{"_id": otherKey}).Decode(&row); err != nil || !validIdentityProfile(row, otherKey, other) {
		t.Fatal("new profile was not a passwordless immutable binding", err)
	}
	row = nil
	if err := users.FindOne(ctx, bson.M{"_id": "alice"}).Decode(&row); err != nil || row["saved_marker"] != "keep" || row["password_hash"] != "legacy" {
		t.Fatal("ordinary account was changed", err)
	}
	// Remove only our synthetic collision, then assert the normal valid
	// profile is accepted and corruption never passes or gets repaired.
	if _, err := users.DeleteOne(ctx, bson.M{"_id": key}); err != nil {
		t.Fatal(err)
	}
	if err := store.checkIdentityNamespace(ctx); err != nil {
		t.Fatal("valid native profile rejected", err)
	}
	for _, bad := range []bson.M{
		{"_id": "ShadowOps:legacy"},
		{"_id": "shadowops:production:" + subject},
		{"_id": "alias", "sso_issuer": identityauth.Issuer},
	} {
		if _, err := users.InsertOne(ctx, bad); err != nil {
			t.Fatal(err)
		}
		if err := store.checkIdentityNamespace(ctx); !errors.Is(err, ErrIdentityNamespaceConflict) {
			t.Fatal("namespace conflict was accepted", err)
		}
		if _, err := users.DeleteOne(ctx, bson.M{"_id": bad["_id"]}); err != nil {
			t.Fatal(err)
		}
	}
	for _, change := range []bson.M{
		{"sso": false}, {"sso_issuer": "https://id.shadowops.dpdns.org"}, {"sso_subject": subject},
		{"password_hash": "legacy"}, {"session_version": 1}, {"email": "recovery@example.invalid"},
	} {
		if _, err := users.UpdateOne(ctx, bson.M{"_id": otherKey}, bson.M{"$set": change}); err != nil {
			t.Fatal(err)
		}
		if err := store.checkIdentityNamespace(ctx); !errors.Is(err, ErrIdentityNamespaceConflict) {
			t.Fatal("corrupt identity profile passed preflight", err)
		}
		if got, err := store.ensureIdentityProfile(ctx, other, time.Now()); got != "" || !errors.Is(err, ErrIdentityNamespaceConflict) {
			t.Fatal("corrupt identity profile was adopted", err)
		}
		if _, err := users.UpdateOne(ctx, bson.M{"_id": otherKey}, bson.M{
			"$set":   bson.M{"sso": true, "sso_issuer": identityauth.Issuer, "sso_subject": other, "password_hash": "", "session_version": int32(0)},
			"$unset": bson.M{"email": ""},
		}); err != nil {
			t.Fatal(err)
		}
	}
	canceled, stop := context.WithCancel(ctx)
	stop()
	if err := store.checkIdentityNamespace(canceled); !errors.Is(err, ErrIdentityNamespaceUnavailable) {
		t.Fatal("unavailable preflight was accepted", err)
	}
}
