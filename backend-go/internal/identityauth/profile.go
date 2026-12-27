package identityauth

import "strings"

// ProfilePrefix reserves a staging-only local profile namespace. It matches
// the central Identity contract used by Chronicles, not a Chess login name.
const ProfilePrefix = "shadowops:staging:"

// ProfileKey maps the immutable subject to a local profile key. This is
// formatting, NOT authentication: callers must verify the live Identity token
// and its audience before accessing any profile.
func ProfileKey(subject string) (string, bool) {
	if !subjectValid(subject) {
		return "", false
	}
	return ProfilePrefix + subject, true
}

func SubjectForProfileKey(key string) (string, bool) {
	subject, ok := strings.CutPrefix(key, ProfilePrefix)
	if !ok || !subjectValid(subject) {
		return "", false
	}
	return subject, true
}

// LegacyNameReserved fences the central namespace only in the canonical
// staging database. Match normalized legacy names, including malformed keys.
func LegacyNameReserved(database, username string) bool {
	return database == "chess_study_staging" && strings.HasPrefix(strings.ToLower(strings.TrimSpace(username)), "shadowops:")
}
