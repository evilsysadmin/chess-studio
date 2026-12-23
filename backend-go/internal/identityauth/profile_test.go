package identityauth

import "testing"

func TestStagingProfileKeyUsesOnlyCanonicalUUID(t *testing.T) {
	key, ok := ProfileKey(testSubject)
	if !ok || key != "shadowops:staging:"+testSubject {
		t.Fatal("canonical subject did not map to the staging profile")
	}
	if subject, ok := SubjectForProfileKey(key); !ok || subject != testSubject {
		t.Fatal("profile mapping did not round-trip")
	}
	for _, subject := range []string{"", "alice", "11111111-1111-1111-8111-111111111111", "11111111-1111-4111-7111-111111111111", "11111111-1111-4111-8111-11111111111A", testSubject + " ", key} {
		if result, ok := ProfileKey(subject); ok || result != "" {
			t.Errorf("noncanonical subject accepted: %q", subject)
		}
	}
	for _, bad := range []string{"alice", "shadowops:production:" + testSubject, "ShadowOps:staging:" + testSubject, key + "/other", key + " "} {
		if result, ok := SubjectForProfileKey(bad); ok || result != "" {
			t.Errorf("foreign profile key accepted: %q", bad)
		}
	}
}
