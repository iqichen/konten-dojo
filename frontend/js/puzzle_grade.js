// Mirror backend.ai.satori_engine.grade_q before any display rounding.
function gradeQ(bestQ, chosenQ) {
  if (!Number.isFinite(bestQ) || !Number.isFinite(chosenQ)) return {grade:"", q_loss:null};
  const q_loss = Math.max(0, bestQ - chosenQ);
  return {grade: q_loss <= 0.10 ? "ok" : q_loss >= 1.00 ? "bad" : "mid", q_loss};
}

function puzzleSaferCut(board, best, move) {
  const validTile = pai => typeof pai === "string" && /^(?:[1-9][mps]|5[mps]r|[ESWNPFC])$/.test(pai);
  if (move.mjai_type !== "dahai" || !["reach", "dahai"].includes(best.mjai_type)
      || !validTile(move.pai) || !validTile(best.pai) || !Array.isArray(board?.riichi_declared)
      || board.riichi_declared.length !== 4 || !board.riichi_declared.every(v => typeof v === "boolean")
      || !Array.isArray(board.discards) || board.discards.length !== 4
      || !board.discards.every(r => Array.isArray(r) && r.every(d => validTile(d?.pai)))) return false;
  const plain = tile => tile?.replace?.(/r$/, "");
  const rivers = board.discards;
  let improves = false;
  for (let seat = 1; seat < 4; seat++) {
    if (board.riichi_declared[seat] !== true) continue;
    if (!rivers[seat].length) return false;
    const safe = new Set(rivers[seat].map(d => plain(d.pai)));
    const offsets = board.reach_offsets?.[seat];
    if (Array.isArray(offsets) && offsets.length === 4 && offsets[seat] > 0 &&
        offsets.every((n,i) => Number.isInteger(n) && n >= 0 && n <= rivers[i].length)) {
      rivers.forEach((river,i) => {
        for (const d of river.slice(offsets[i])) safe.add(plain(d.pai));
      });
    }
    if (!safe.has(plain(move.pai))) return false;
    if (!safe.has(plain(best.pai))) improves = true;
  }
  return improves;
}

function assessPuzzleChoice(target, move) {
  const best = target?.ranked?.[0];
  const result = gradeQ(best?.q, move?.q);
  const defensive_ok = result.q_loss != null && !target._missingTable && puzzleSaferCut(target.board, best, move);
  return {...result, defensive_ok};
}

function puzzleGrade(move) {
  return gradeQ(pzData?.ranked?.[0]?.q, move?.q).grade;
}


