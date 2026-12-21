/* Saves shortly after the last change, and never overwrites a teammate's work.
 * States: saved, saving, unsaved, clash. */
import { StaleRevisionError } from "./store.js";

export function createAutosave({ plan, save, onState, onAdopt, delayMs = 800, retryMs = 5000 }) {
  let rev = plan.rev, edits = 0, savedEdits = 0, saving = false, theirs = null, early = null, timer = null;
  const a = { plan };
  const dirty = () => edits !== savedEdits;
  const later = ms => { clearTimeout(timer); timer = setTimeout(a.flush, ms); };
  const clash = other => { theirs = other; clearTimeout(timer); onState("clash"); };
  const adopt = other => { a.plan = other; rev = other.rev; savedEdits = edits; onAdopt(other); onState("saved"); };

  a.dirty = dirty;
  a.changed = () => {
    edits += 1;
    if (theirs) return;
    onState("saving");
    later(delayMs);
  };
  a.flush = async () => {
    clearTimeout(timer);
    if (saving || theirs || !dirty()) return;
    saving = true;
    const upTo = edits;
    let failed = null;
    try {
      rev = await save(structuredClone(a.plan), rev);
      savedEdits = upTo;
    } catch (e) { failed = e; }
    saving = false;
    const seen = early;
    early = null;
    if (failed instanceof StaleRevisionError && failed.current) return clash(failed.current);
    if (failed) { onState("unsaved"); return later(retryMs); }
    if (seen && seen.rev > rev) return a.remote(seen);
    if (dirty()) return later(delayMs);
    onState("saved");
  };
  a.remote = other => {
    if (!other || other.rev <= rev) return;
    if (saving) { early = other; return; }       // may be our own save coming back
    if (theirs || dirty()) return clash(other);
    adopt(other);
  };
  a.resolve = choice => {
    const other = theirs;
    theirs = null;
    if (choice === "theirs") return adopt(other);
    rev = other.rev;
    edits += 1;
    onState("saving");
    a.flush();
  };
  return a;
}
