export default function ReleaseUpdateNotes({ notes }) {
  return (
    <div className="release-update-notes">
      <strong>Novedades</strong>
      <ul>{notes.slice(0, 3).map(note => <li key={note.id}>{note.text}</li>)}</ul>
      {notes.length > 3 && (
        <details>
          <summary>Más novedades</summary>
          <ul>{notes.slice(3).map(note => <li key={note.id}>{note.text}</li>)}</ul>
        </details>
      )}
    </div>
  );
}
