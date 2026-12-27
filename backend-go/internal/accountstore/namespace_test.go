package accountstore

import (
	"context"
	"errors"
	"testing"

	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

func TestStagingLegacyNamespaceFailsBeforeMongo(t *testing.T) {
	// No connection or writes are needed: every guarded operation must return
	// before Mongo selection, even with no reachable database.
	client, err := mongo.Connect(options.Client().ApplyURI("mongodb://127.0.0.1:1"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = client.Disconnect(context.Background()) })
	s := New(client.Database(stagingIdentityDatabase), 0)
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	name := " SHADOWOPS:STAGING:abc "
	if err := s.Create(ctx, name, "hash", "", "now"); !errors.Is(err, ErrIdentityNamespaceConflict) {
		t.Fatal(err)
	}
	if found, _, err := s.AuthState(ctx, name); found || err != nil {
		t.Fatalf("auth state: %v %v", found, err)
	}
	if _, found, err := s.ByUsername(ctx, name); found || err != nil {
		t.Fatalf("legacy lookup: %v %v", found, err)
	}
	if _, _, err := s.UpdatePassword(ctx, name, "hash"); !errors.Is(err, ErrIdentityNamespaceConflict) {
		t.Fatal(err)
	}
	if err := s.UpdateEmail(ctx, name, "email"); !errors.Is(err, ErrIdentityNamespaceConflict) {
		t.Fatal(err)
	}
	if _, err := s.Delete(ctx, name); !errors.Is(err, ErrIdentityNamespaceConflict) {
		t.Fatal(err)
	}
	if New(client.Database("chess_study"), 0).legacyNameReserved(name) || s.legacyNameReserved("alice") {
		t.Fatal("legacy compatibility changed")
	}
}
