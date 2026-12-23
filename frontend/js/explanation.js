// Display weights only. Native grades use unrounded relative_pt.
function puzzleDisplayWeight(loss) {
  return Math.exp(-loss / 0.85);
}

function puzzleWeightedOptions(target, pick) {
  const list = [...target.ranked];
  const extra = target.mode === "free" && pick && !list.some(o => actionKey(o) === actionKey(pick));
  if (extra) list.push(pick);
  // A free discard outside the top four changes the pool. Some old saves only have Q.
  if (!extra && list.every(o => Number.isFinite(o.rel_prob))) return list;
  if (!list.length || !list.every(o => Number.isFinite(o.q))) return list;
  const maxQ = Math.max(...list.map(o => o.q));
  const weights = list.map(o => puzzleDisplayWeight(maxQ - o.q));
  const total = weights.reduce((a, b) => a + b, 0);
  return list.map((o, i) => ({ ...o, rel_prob: +(100 * weights[i] / total).toFixed(1) }));
}

// Keep the complete scored pool for export, including extra legal actions.
function puzzleDisplayList(target, pick) {
  return puzzleWeightedOptions(target, pick).filter((o,i) => i < 4 || actionKey(o) === actionKey(pick));
}

function evidenceText(value) {
  return String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;").replaceAll('"', "&quot;");
}

function rateText(p) {
  return !Number.isFinite(p) || p < 0 || p > 1 ? "" : p > 0 && p < .001 ? "＜0.1%" : (100*p).toFixed(1)+"%";
}

function pointsText(v) {
  return Number.isFinite(v) && v > 0 ? Math.round(v)+"点" : "";
}

function hasImmediateRisk(o) {
  return ["dahai","reach"].includes(o?.mjai_type) && Number.isFinite(o.p_deal_in_now)
    && o.p_deal_in_now >= .001 && o.p_deal_in_now <= 1;
}

function moveEvidence(o, expanded = false) {
  if (o?.radar_v !== 3) return "";
  const parts = [];
  if (hasImmediateRisk(o)) {
    const seats = [["shimocha","下"],["toimen","对"],["kamicha","上"]];
    for (const [key, name] of seats) {
      const opp = Array.isArray(o.opponents) && o.opponents.find(p => p?.relative === key);
      const rate = rateText(opp?.deal_in_prob);
      if (rate && opp.deal_in_prob >= .001) parts.push(name+rate+(expanded && pointsText(opp.cond_loss_points) ? " · 均损"+pointsText(opp.cond_loss_points) : ""));
    }
    if (pointsText(o.conditional_loss)) parts.push("铳均损 "+pointsText(o.conditional_loss));
  }
  if (!expanded) return parts.join("　");
  const routes = [["riichi","立直"],["dama","默听"],["called","副露"]]
    .map(([k,label]) => [label,o.attack?.route_probs?.[k]]).filter(([,p]) => p >= .001 && rateText(p));
  if (routes.length) parts.push(routes.map(([name,p]) => name+"和 "+rateText(p)).join(" · "));
  return parts.join("　");
}

function puzzleRadar(target, choices, other) {
  const first = choices[0];
  const modern = first?.radar_v === 3 && other?.radar_v === 3;
  const legacy = ["Satori 2.0", "satori-2.0"].includes(target.model_tag);
  if (modern ? target.model_tag !== SATORI_MODEL_TAG : !legacy) return "";
  const axes = modern ? ["speed","shape","win","value","safety","control"] : ["speed", "shape", "residual", "risk", "value"];
  const valid = o => {
    if (modern) return o?.radar_v === 3 && axes.every(k => {
      const v = o.teaching_axes?.[k];
      return Number.isFinite(v) && v >= 0 && v <= 100;
    });
    if (o?.radar_v === 3 || o?.mjai_type !== "dahai" || o.attribution_available === false) return false;
    const parts = axes.map(key => o.components?.[key]);
    return parts.every(Number.isFinite) && Math.abs(parts.reduce((a,b) => a+b) - o.q) <= 0.00051;
  };
  if (!valid(first) || !valid(other)) return "";

  // Share the same scale for each axis across all local comparisons.
  const pool = choices.filter(valid);
  const spokes = axes.map((key,i) => {
    const angle = i * 2 * Math.PI / axes.length;
    const values = pool.map(o => modern ? o.teaching_axes[key] : o.components[key]);
    const min = Math.min(...values), max = Math.max(...values);
    const point = r => [(105 + r*Math.sin(angle)).toFixed(2), (95 - r*Math.cos(angle)).toFixed(2)];
    const score = o => modern ? o.teaching_axes[key] / 100 : max === min ? .57 : .18 + .78 * (o.components[key] - min) / (max - min);
    return {point, score};
  });
  const seals = modern ? [
    ["速","向听与进张"], ["形","有效牌种与听口"], ["和","和牌概率"],
    ["番","和牌均点与满贯潜力"], ["守","即时放铳安全度"], ["控","相对收益与高额损失控制"],
  ] : [
    ["速","速：进张与听牌效率"], ["形","形：牌形与搭子质量"],
    ["势","势：场况及其他综合因素"], ["守","守：防守与避铳能力"],
    ["番","番：打点与和牌价值"],
  ];
  const differences = spokes.map(({score}, i) => ({i, delta:score(first) - score(other)}));
  const leaders = differences.filter(d => Math.abs(d.delta) >= .12)
    .sort((a,b) => Math.abs(b.delta) - Math.abs(a.delta)).slice(0,2);
  const seal = ([name, hint], i) => {
    if (modern) {
      const detail = o => {
        const raw = [Number.isInteger(o.shanten) && Number.isInteger(o.ukeire) ? o.shanten+"向听 · "+o.ukeire+"枚" : "",
          Number.isInteger(o.ukeire_kinds) ? o.ukeire_kinds+"种" : "", rateText(o.attack?.total_win_prob),
          [pointsText(o.attack?.expected_win_points), rateText(o.attack?.mangan_plus_prob) && "满贯以上 "+rateText(o.attack.mangan_plus_prob)].filter(Boolean).join(" · "),
          rateText(o.p_deal_in_now),
          Number.isFinite(o.relative_pt) ? o.relative_pt.toFixed(2)+" pt" : ""][i];
        return o.teaching_axes[axes[i]] + " 分" + (raw ? " · "+raw : "");
      };
      hint += "｜首选 "+detail(first)+" / 对照 "+detail(other);
    }
    const lead = leaders.find(d => d.i === i);
    const tone = lead ? (lead.delta > 0 ? " primary" : " secondary") : "";
    return `<g class="pz-seal${tone}" transform="translate(${spokes[i].point(90)})">
      <title>${evidenceText(hint)}</title>
      <text y="0" dy=".35em"><title>${evidenceText(hint)}</title>${name}</text>
    </g>`;
  };
  const gradient = target.live ? "playRadarFill" : "pzRadarFill";
  const grid = [24,48,72].map(r => `<path d="M${spokes.map(s => s.point(r)).join("L")}Z"/>`).join("");
  const layer = (o, color, dashed) => {
    const points = spokes.map(s => s.point(72 * s.score(o)));
    return `<g fill="${color}">
      <polygon points="${points.join(" ")}" stroke="${color}" fill="${dashed ? color : `url(#${gradient})`}"
        stroke-width="2" stroke-linejoin="round" ${dashed ? 'fill-opacity=".09" stroke-dasharray="5 3"' : ""}/>
      ${points.map(([x,y]) => `<circle cx="${x}" cy="${y}" r="2.2"/>`).join("")}
    </g>`;
  };
  const label = o => evidenceText(puzzleActionName(o));
  return `<figure class="pz-radar">
    <svg viewBox="0 -14 210 218" role="img" aria-label="首选 ${label(first)} 与 ${label(other)} ${modern ? "六" : "五"}维对比">
      <defs><radialGradient id="${gradient}" gradientUnits="userSpaceOnUse" cx="105" cy="95" r="72">
        <stop stop-color="#34d399" stop-opacity=".08"/>
        <stop offset="1" stop-color="#5eead4" stop-opacity=".34"/>
      </radialGradient></defs>
      <title>${modern ? "六维评分固定 0–100 分，越靠外越高。悬停各轴查看首选和对照。" : "五维评分按本题候选相对缩放，越靠外评分越高。「守」反映综合防守表现，与即铳率分别展示。「势」涵盖场况及其他综合因素，不能单独解读为顺位优势。"}</title>
      <g fill="none" stroke="#96c6b5" stroke-opacity=".26">
        ${grid}<path d="${spokes.map(s => `M105 95L${s.point(72)}`).join("")}" stroke-opacity=".18"/>
      </g>
      ${layer(first,"#5eead4",false)}${layer(other,"#f5b95b",true)}
      <g text-anchor="middle">${seals.map(seal).join("")}</g>
    </svg></figure>`;
}

function rolloutStatus(target) {
  if (target.analysis_status === "computing")
    return `模拟中 (${target.analysis_completed ?? 0}/500)…`;
  return {error:"模拟未完成", cancelled:"已取消"}[target.analysis_status] || "";
}

const rolloutDrawers = new Set();

function toggleRolloutDrawer(button) {
  const open = button.getAttribute("aria-expanded") !== "true";
  button.setAttribute("aria-expanded", String(open));
  button.closest(".pz-routes").querySelector(".pz-extra").hidden = !open;
  if (open) rolloutDrawers.add(button.dataset.key);
  else rolloutDrawers.delete(button.dataset.key);
}

function rolloutPair(values, separator = " / ") {
  return values.map((value,i) => `<span class="${i ? "a" : "j"}">${evidenceText(value)}</span>`).join(separator);
}

function rolloutRoutes(target, moves, rows, n) {
  const parts = [
    ["和","win_rate","#5eead4"], ["铳","deal_in_rate","#e88380"],
    ["被自摸","tsumo_loss_rate","#8da2e8"], ["横移","other_ron_rate","#3b554c"],
    ["流局","draw_rate","#e6b461"]
  ];
  const complete = r => parts.every(([,k]) => Number.isFinite(r[k]) && r[k] >= 0);
  const tags = r => {
    const list = r.route_yaku?.length ? r.route_yaku : r.top_yaku;
    return Array.isArray(list) ? list.filter(Boolean).slice(0,3) : [];
  };
  if (!rows.some(r => complete(r) || tags(r).length)) return "";
  const b = rows[1];
  const pair = [b?.paired_baseline_better_pct,b?.paired_tie_pct,b?.paired_selected_better_pct];
  const summary = n >= 200 && pair.every(Number.isFinite)
    ? `<span title="同一局面配对，按首选相对第二手的软截尾收支比较胜平负">· 胜${pair[0]}/平${pair[1]}/负${pair[2]}%</span>` : "";
  const extra = [["后续立直率","riichi_rate"],["后续副露率","call_rate"],["顺位上升","rank_up_rate"],
    ["顺位下降","rank_down_rate"],["流局听牌率","draw_tenpai_rate"]]
    .filter(([,k]) => rows.some(r => Number.isFinite(r[k])))
    .map(([name,k]) => `<div>${name} <b>${rolloutPair(rows.map(r => Number.isFinite(r[k]) ? r[k]+"%" : "—"))}</b></div>`).join("");
  const key = JSON.stringify([!!target.live,target.puzzle_id,...moves.map(actionKey)]);
  const open = rolloutDrawers.has(key);
  const groups = rows.map((r,i) => {
    const chips = tags(r).map(y =>
      `<span class="pz-yaku-chip ${i ? "ca" : "cj"}">${evidenceText(y.name)} <b>${evidenceText(y.pct)}%</b></span>`).join("");
    const title = parts.map(([label,k]) => label + " " + r[k] + "%").join(" · ");
    const bar = complete(r) ? `<div class="pz-outcomes" title="${title}" role="img" aria-label="${title}">
      ${parts.map(([,k,c]) => `<i style="flex:${r[k]};background:${c}"></i>`).join("")}</div>` : "";
    return `<div class="pz-route"><div title="${r.route_yaku?.length ? "听牌及和牌路线，未和牌按一个代表性和张估算" : "和牌役种"}">
      <b>${evidenceText(puzzleActionName(moves[i]))}</b>${chips}</div>${bar}</div>`;
  }).join("");
  const legend = rows.every(complete) ? parts.filter(([,k]) => k !== "other_ron_rate")
    .map(([name,k,c]) => `<span><i style="background:${c}"></i>${name} ${rows.map(r => Math.round(r[k])).join("/")}%</span>`).join("") : "";
  return `<div class="pz-routes"><div class="pz-route-head"><b>结局与路线</b>${summary}
    ${extra ? `<button type="button" data-key="${evidenceText(key)}" aria-expanded="${open}" onclick="toggleRolloutDrawer(this)">立直与顺位</button>` : ""}</div>
    ${groups}<div class="pz-outcome-key">${legend}</div>
    <div class="pz-extra" ${open ? "" : "hidden"}>${extra}</div></div>`;
}

function rolloutMetrics(rows, labels, n) {
  const has = k => rows.every(r => Number.isFinite(r[k]));
  const subline = (label, format) => {
    const values = rows.map(format);
    return {html: label + " " + rolloutPair(values, "/"), title: label + " " + values.join("/")};
  };
  const metric = (name, k, note, tone = "") => {
    if (!has(k)) return "";
    const ev = k === "robust_ev";
    const values = rows.map(r => ev ? (r[k] > 0 ? "+" : "") + r[k] : r[k].toFixed(n >= 200 ? 1 : 0) + "%");
    const title = values.map((value,i) => labels[i] + " " + value).join(" / ");
    const main = rolloutPair(values, ev ? " vs " : "/");
    return `<div class="pz-public-metric${ev ? " pz-public-ev" : ""}">
      <div>${name}</div><strong title="${title}">${main}</strong>
      ${note?.html ? `<small class="${tone}" title="${evidenceText(note.title)}">${note.html}</small>` : ""}</div>`;
  };
  const c = rows[1]?.comparison;
  let verdict = "", tone = "";
  if (Number.isFinite(c?.half_width)) {
    if (c.status === "close") verdict = "误差内";
    else if (["baseline_higher","selected_higher"].includes(c.status) && Number.isFinite(c.delta)) {
      tone = c.status === "baseline_higher" ? "baseline" : "selected";
      verdict = (tone === "baseline" ? "首选" : labels[1].slice(0,2)) + " +" + Math.abs(c.delta);
    }
    if (verdict) verdict += ` (±${c.half_width})`;
  }
  const few = r => (r.wins ?? Math.round(r.win_rate * n / 100)) < 10;
  const win = has("robust_win_pts") && (rows.every(few)
    ? {html:"均 样本少", title:"和均 样本少"}
    : subline("均", r => few(r) ? "样本少" : "+" + r.robust_win_pts));
  const instant = has("instant_deal_in_rate") && subline("即铳", r => Math.round(r.instant_deal_in_rate) + "%");
  const loss = has("avg_deal_in_pts") && rows.every(r => r.deal_ins >= 10) &&
    subline("均损", r => "-" + r.avg_deal_in_pts);
  const risk = instant && loss ? {html:instant.html, title:instant.title + " · " + loss.title} : instant || loss;
  const tsumo = has("tsumo_loss_rate") && subline("被自摸", r => Math.round(r.tsumo_loss_rate) + "%");
  return metric("局均收支","robust_ev",{html:verdict, title:[verdict,c?.detail].filter(Boolean).join(" · ")},tone) +
    metric("和牌率","win_rate",win) + metric("放铳率","deal_in_rate",risk) +
    metric("听牌率","tenpai_rate",tsumo);
}

function outcomePanel(moves) {
  if (!moves.every(m => m.radar_v === 3 && m.attack)) return {body:"", routes:""};
  const route = [["riichi","立直","#5eead4"],["dama","默听","#e6b461"],["called","副露","#8da2e8"]];
  const share = (m,k) => {
    const p = m.attack.route_probs?.[k], total = m.attack.total_win_prob;
    return total > 0 && Number.isFinite(p) && p >= 0 ? Math.min(1,p / total) : null;
  };
  const net = m => {
    const v = ["attack_eff","attack_val","defense_eff","defense_val"].map(k=>m.ledger_vs_best?.[k]);
    return v.every(Number.isFinite) ? Math.round(v.reduce((a,b)=>a+b,0)) : null;
  };
  const pair = fn => rolloutPair(moves.map(m=>fn(m) ?? "—"),"/");
  const pct = p => rateText(p) || "—";
  const points = x => Number.isFinite(x) && x > 0 ? Math.round(x) : "—";
  const cell = (name,main,note,hint) => `<div class="pz-public-metric" title="${evidenceText(hint)}">
    <div>${name}</div><strong>${pair(main)}</strong><small>${note}</small></div>`;
  const threats = moves.map(m=>puzzleActionName(m)+" "+moveEvidence(m,true)).join(" ｜ ");
  const loss = m => hasImmediateRisk(m) ? points(m.conditional_loss) : "—";
  const losses = moves.some(m=>loss(m) !== "—") ? "均损 "+pair(loss) : "";
  const body = cell("攻防净差", net, pair(m=>Number.isFinite(m.relative_pt) ? m.relative_pt.toFixed(3) : "—")+" pt",
      "相对首选的进攻与即时防守期望差（点）及策略相对价值（pt）") +
    cell("和牌率",m=>pct(m.attack.total_win_prob),"均 "+pair(m=>points(m.attack.expected_win_points)),"和牌时平均打点") +
    cell("即铳率",m=>pct(m.p_deal_in_now),losses,threats) +
    cell("满贯+",m=>pct(m.attack.mangan_plus_prob),pair(m=>{
      const best = route.filter(([k])=>share(m,k)>0).sort(([a],[b])=>share(m,b)-share(m,a))[0];
      return best?.[1];
    }),"和牌中满贯及以上占比与主要路线");
  const routes = moves.map(m=>{
    const shares = route.map(([k])=>share(m,k));
    if (!shares.every(Number.isFinite)) return "";
    const bars = route.map(([,name,color],i)=>`<i style="flex:${shares[i]} 0 0;background:${color}" title="${name} ${pct(shares[i])}"></i>`).join("");
    const parts = route.map(([,name,color],i)=>`<span style="color:${color}">${name} ${pct(shares[i])}</span>`).join(" ");
    return `<div class="pz-route"><div><b>${evidenceText(puzzleActionName(m))}</b> ${parts}</div><div class="pz-outcomes">${bars}</div></div>`;
  }).join("");
  return {body, routes:routes ? `<div class="pz-routes" aria-label="和牌路线占比">${routes}</div>` : ""};
}

function publicEvidence(target, pick, radar = "", other) {
  if (!target.analysis && !target.puzzle_id && !radar && !target.ranked[0]?.attack) return "";
  const first = target.ranked[0];
  const second = target.live && !target.summary_label && target.topic !== "手切与摸切"
    ? (!pick || (target.grade ?? gradeQ(first.q, pick.q, pick.relative_pt, target.model_tag).grade) === "ok" ? null : pick)
    : (!target.live && other ? other : pick && actionKey(pick) !== actionKey(first) ? pick
      : target.ranked.find(o => o.is_contrast) || target.ranked[1] || null);
  const moves = second ? [first, second] : [first];
  const key = moves.map(o => `<span>${evidenceText(puzzleActionName(o))}</span>`).join("");
  const rows = moves.map(o => target.analysis?.[actionKey(o)]);
  const running = target.analysis_status === "computing";
  const ready = !running && rows.every(Boolean);
  const n = ready ? (target.n_rollouts ?? rows[0].n_rollouts) : null;
  const title = running ? rolloutStatus(target) : ready && Number.isInteger(n) && n > 0 ? `${n}盘${n === 500 ? "精算" : "模拟"}` : "";
  const done = ready && n === 500;
  const scope = running ? target.simulatedPair : moves.map(puzzleActionName).join(" vs ");
  const button = !target.puzzle_id || done || moves.length < 2 ? "" : `<button type="button" class="pz-deep-btn${running ? " running" : ""}"
    title="${evidenceText(scope)}" aria-label="${running ? "取消模拟" : "推演"} ${evidenceText(scope)}" id="${target.live ? "playDeepBtn" : "pzDeepBtn"}" onclick="triggerDeepRollout(${!!target.live})"
    >${running ? "取消" : "500盘"}</button>`;
  const labels = moves.map((o,i) => (i ? (actionKey(o) === actionKey(pick) ? "你选 " : o === target.ranked[1] ? "次选 " : "对照 ") : "首选 ") + evidenceText(puzzleActionName(o)));
  const status = !running && rolloutStatus(target);
  const instant = ready ? {} : outcomePanel(moves);
  const body = ready ? rolloutMetrics(rows, labels, n) : instant.body;
  return `<section class="pz-comparison" aria-label="${target.puzzle_id ? "模拟，" + labels.join(" / ") : first.radar_v === 3 ? "六维对比" : "五维对比"}">
    <div class="pz-comparison-head">
      <div class="pz-legend">${key}</div>
      ${target.puzzle_id || ready ? `<div class="pz-public-head"><b role="status">${title}</b>${button}</div>` : ""}
    </div>
    ${radar}
    ${(body || status || running) ? `<div class="pz-public-box" role="group" aria-label="模拟，${labels.join(" / ")}">
      ${running && scope ? `<small>正在模拟 ${evidenceText(scope)}</small>` : ""}
      ${status ? `<span role="status">${status}</span>` : ""}
      ${body}
    </div>` : ""}
    ${ready ? rolloutRoutes(target, moves, rows, n) : instant.routes || ""}
  </section>`;
}

function handLink(tiles, label) {
  if (!tiles.length) return "";
  return `role="button" tabindex="0" data-hand-tiles="${evidenceText(tiles.join(" "))}"
          aria-label="${evidenceText(label)}，点击高亮对应手牌" title="点击高亮对应手牌，再次点击取消"`;
}

function puzzleCallGroup(o) {
  if (!["chi","pon","daiminkan"].includes(o.mjai_type) || !Array.isArray(o.consumed)) return [];
  const tiles = [o.pai, ...o.consumed];
  if (tiles.length !== (o.mjai_type === "daiminkan" ? 4 : 3) ||
      !tiles.every(t => /^(?:[1-9][mps]|5[mps]r|[ESWNPFC])$/.test(t))) return [];
  return tiles.sort();
}

function markDiscardOrigins(rows) {
  const origin = o => o.native_mjai?.tsumogiri ?? o.tsumogiri ??
    (Number.isInteger(o.action_id) ? !!(o.action_id % 20 & 2) : undefined);
  for (const o of rows) {
    if (!["dahai", "reach"].includes(o.mjai_type) || !o.pai || typeof origin(o) !== "boolean") continue;
    if (rows.some(b => b.mjai_type === o.mjai_type && b.pai === o.pai && origin(b) === !origin(o))) {
      o.label = puzzleActionName(o).replace(/（[手摸]切）$/, "") + (origin(o) ? "（摸切）" : "（手切）");
    }
  }
}

function puzzleActionName(o) {
  const group = puzzleCallGroup(o);
  if (group.length && o.mjai_type === "chi") {
    const ranks = group.map(t => "〇一二三四五六七八九"[Number(t[0])]).join("");
    const suit = {m:"万", p:"筒", s:"索"}[o.pai[1]];
    if (suit && ranks.length === 3) return "吃" + ranks + suit + (o.consumed.some(t => t.endsWith("r")) ? "·用赤" : "");
  }
  const name = (o.label || o.pai || "").replace(/\s*\((?:[1-9][mps]r?|[ESWNPFC])\)$/, "").replaceAll(" ", "");
  return group.length && o.consumed.some(t => t.endsWith("r")) ? name + "·用赤" : name;
}

function scoreHeading(target, defensive) {
  const live = target.live === true;
  const folded = live && liveFolded;
  return `<div class="pz-score-head" title="百分比表示相对推荐度，并非和牌率。条长以首选为基准。">
    <b>${evidenceText(target.model_tag || SATORI_MODEL_TAG)} 推荐度</b>
    ${defensive && !folded ? '<span class="pz-topic">防守合理</span>' : live ? "" : "<span>点击对比</span>"}
    ${live ? `<button type="button" class="live-fold" onclick="toggleLiveCoach()"
      aria-expanded="${!folded}" aria-label="${folded ? "展开" : "收起"}复盘">${folded ? "▸" : "▾"}</button>` : ""}
  </div>`;
}

function puzzleScores(target, choices, pick, other, dt, diff) {
  const taught = other;
  const hasTile = o => o.pai && /^(?:[1-9][mps]|5[mps]r|[ESWNPFC])$/.test(o.pai);
  const isDiscard = o => hasTile(o) && ["dahai", "reach"].includes(o.mjai_type);
  const validRisk = p => Number.isFinite(p) && p >= 0 && p <= 1;
  const pressure = target.board?.riichi_declared?.slice(1).some(Boolean) ||
    target.board?.melds?.slice(1).some(ms => ms.filter(m => m.type !== "ankan").length >= 2);
  const rows = choices.map((o, i) => {
    const mine = actionKey(o) === actionKey(pick);
    const tag = i === 0 ? (mine ? (target.live && !target.agreed ? "两手都好" : "同选") : "首选") : mine ? "你选"
      : actionKey(other) === actionKey(o) ? "对照" : "";
    const letter = target.mode === "free" ? "" : target.options.find(t => actionKey(t) === actionKey(o))?.letter;
    const tile = hasTile(o)
      ? tileHtmlForBoard(o.pai, dt, "xs") : "";
    const action = puzzleActionName(o);
    const percent = Number.isFinite(o.rel_prob) && o.rel_prob >= 0 && o.rel_prob <= 100 ? o.rel_prob : null;
    // Percentages remain the original candidate weights. The longest bar is always full.
    const {grade, q_loss} = gradeQ(choices[0].q, o.q, o.relative_pt, target.model_tag);
    const width = q_loss == null ? 0 : 100 * puzzleDisplayWeight(q_loss);
    const an = target.analysis?.[actionKey(o)];
    const key = !i ? "ai" : actionKey(taught) === actionKey(o) ? "user" : null;
    const sh = o.shanten ?? an?.shanten ?? (key && diff?.[key + "_shanten"]);
    const count = o.ukeire ?? an?.ukeire ?? (key && diff?.[key + "_ukeire"]);
    const isCut = isDiscard(o);
    let shape = "";
    if (isCut && !target._missingTable && Number.isInteger(sh) && sh >= 0 && Number.isInteger(count)) {
      const furiten = !sh && key && diff?.[key + "_furiten"];
      shape = sh ? `${sh}向听·${count}枚` : `${furiten ? "振听" : "听牌"}·余${count}枚`;
    }
    const p = o.p_deal_in_now;
    const risk = isCut && validRisk(p) && !(o.mjai_type === "reach" && o.radar_v !== 3 && p === 0)
      ? `<span class="pz-cut-risk${p >= .03 ? " warn" : ""}">即铳 ${rateText(p)}</span>` : "";
    const facts = pressure || p >= .03 ? moveEvidence(o) : "";
    const control = i && !target.live ? `role="button" tabindex="0" data-compare="${actionKey(o)}" aria-pressed="${other === o}"` : "";
    return `<div class="pz-score-row pz-choice ${grade}${i === 0 ? " first" : ""}${mine ? " mine" : ""}" ${control}>
      <div class="pz-score-action"><span class="pz-score-tile">
        ${letter ? `<small>${evidenceText(letter)}</small>` : ""}${tile}<b>${evidenceText(action)}</b></span>
        ${tag ? `<em>${tag}</em>` : ""}</div>
      <div class="pz-score-weight">
        <span class="pz-score-info"><span class="pz-score-shape">${shape}</span>${risk}</span>
        <span class="pz-score-grade ${grade}">${puzzleGradeLabel(grade)}</span>
        <strong>${percent == null ? "—" : percent + "%"}</strong>
        <span class="pz-score-track" aria-hidden="true"><i style="width:${width}%"></i></span>
      </div>
      ${facts ? `<small class="pz-model-facts" title="${moveEvidence(o,true)}">${facts}</small>` : ""}
    </div>`;
  });
  const defensive = target.live ? target.defensive_ok : assessPuzzleChoice(target, pick).defensive_ok;
  return `<div class="pz-scores" role="group" aria-label="${evidenceText(target.model_tag || SATORI_MODEL_TAG)} 对各选项的评价">
    ${scoreHeading(target, defensive)}${rows.join("")}</div>`;
}

function puzzleDiagram(diagram, dt, hand, interactive = true) {
  if (!diagram?.rows?.length) return "";
  const link = interactive ? handLink : () => "";
  const waiting = diagram.kind === "waits";
  const face = (p, cls = "") => tileHtmlForBoard(p, dt, "xs", cls);
  const ghost = diagram.rows.some(row => row.ghost?.length);
  const rows = diagram.rows.map(r => {
    const available = hand.slice();
    const draw = waiting ? [] : (r.held || r.groups.flat()).filter(p => {
      const i = available.indexOf(p);
      if (i < 0) return false;
      available.splice(i, 1);
      return true;
    });
    const groups = r.groups.map((g, i) => {
      const real = g.map(p => r.dead?.includes(p) ? `<span class="pz-dead" title="已见尽">${face(p)}</span>` : face(p));
      const needed = i === r.groups.length-1 ? (r.ghost || []).map(p =>
        `<span class="pz-ghost" title="所需牌张">${face(p)}</span>`).join("") : "";
      if (needed) real.splice(r.ghost_at ?? real.length, 0, needed);
      return `<span class="pz-diagram-group">${real.join("")}</span>`;
    }).join("");
    const cut = r.cut && diagram.kind !== "route" ? `<span class="pz-diagram-cut" ${link([r.cut], "切牌")}>切 ${face(r.cut)}</span><span class="pz-arrow" aria-hidden="true">→</span>` : "";
    const note = r.note ? `<span class="pz-diagram-note">${evidenceText(r.note)}</span>` : "";
    return `<div class="pz-diagram-row${r.furiten ? " furiten" : ""}">
      ${cut}<span class="pz-diagram-label">${evidenceText(r.label)}</span>
      <div class="pz-diagram-groups" ${link(draw, r.label)}>${groups}</div>${note}
    </div>`;
  }).join("");
  const key = ghost ? "虚线待补" : waiting ? (diagram.rows.some(r => r.dead?.length) ? "划线已见尽" : "") : interactive ? "点牌图看手牌" : "";
  return `<div class="pz-hand-diagram" data-kind="${evidenceText(diagram.kind)}">
    <div class="pz-diagram-title"><b>${evidenceText(diagram.title)}</b><span>${key}</span></div>
    ${rows}</div>`;
}

function puzzleGlossary(target, explanation) {
  if (target.level !== "silver") return "";
  const terms = puzzleTerms(explanation).map(t => t.term);
  if (target.ranked.some(o => ["reach","dahai"].includes(o.mjai_type))) {
    const extra = target.ranked.every(o => o.shanten === 0) ? ["听牌"] : ["向听","进张"];
    for (const t of extra) if (!terms.includes(t) && puzzleTermMeaning(t)) terms.push(t);
  }
  if (!terms.length) return "";
  const active = terms.includes(target._term) ? target._term : terms[0];
  return `<div class="pz-glossary">
    <div role="group" aria-label="本题术语">${terms.map(t =>
      `<button type="button" data-term="${t}" aria-pressed="${t === active}">${t}</button>`).join("")}</div>
    <div class="pz-meaning" aria-live="polite">${evidenceText(puzzleTermMeaning(active))}</div>
  </div>`;
}

function comparisonMove(target, pick, choices = puzzleDisplayList(target, pick)) {
  const others = choices.slice(1);
  return others.find(o => actionKey(o) === target._compareIdx)
    || others.find(o => actionKey(o) === actionKey(pick)) || others.find(o => o.is_contrast) || others[0];
}

function lessonKey(target, pick) {
  return actionKey(target.ranked[0]) + "::" + actionKey(comparisonMove(target, pick));
}

function puzzleDiffCard(target, pick, dt, diff) {
  if (target.live === true && liveFolded) return scoreHeading(target, false);
  const choices = puzzleDisplayList(target, pick);
  const other = comparisonMove(target, pick, choices);
  const lesson = diff?.explanation || diff?.call;
  const rawLead = lesson?.tip?.lead || lesson?.summary || (target._missingTable ? "存档缺少完整牌面。"
    : diff === null ? "正在核对牌形…" : diff?.error ? "未能核对牌形。" : "");
  const leadParts = rawLead.split(/[。；]/).map(s => s.trim()).filter(Boolean);
  const lead = leadParts.length ? leadParts[0] + (/[。！？…]$/.test(leadParts[0]) ? "" : "。") : rawLead;
  const follow = lesson?.tip?.follow;
  const points = [...leadParts.slice(1), ...(follow || "").split(/[。；]/).map(s => s.trim()).filter(Boolean)];
  const theme = lesson?.theme;
  const tagged = Array.isArray(lesson?.points) && lesson.points.length;
  const items = tagged ? lesson.points.slice(0, 2).map(p =>
    `<li class="has-tag"><span class="pz-ai-tag${p.tone === "warn" ? " warn" : ""}">${evidenceText(p.label)}</span><span>${evidenceText(p.text)}</span></li>`
  ).join("") : points.map(s => `<li>${evidenceText(s)}</li>`).join("");
  const meta = target.majsoul_meta;
  const details = [choices[0],other].filter(o => moveEvidence(o,true));
  return `<section class="pz-diff-card"><div class="pz-diff-bar">
    ${puzzleScores(target, choices, pick, other, dt, diff)}
    ${target.live && !other ? "" : publicEvidence(target, pick, puzzleRadar(target, choices, other), other)}
    ${details.length ? `<details class="pz-model-detail"><summary>${details.some(hasImmediateRisk) ? "分家危险度与和牌路线" : "和牌路线"}</summary>
      ${details.map(o => `<p><b>${evidenceText(puzzleActionName(o))}</b> ${moveEvidence(o,true)}</p>`).join("")}</details>` : ""}
    ${lead ? `<div class="pz-diff-bar-txt">
      ${lesson ? `<div class="pz-ai-kicker" data-topic="AI解析">AI解析${theme ? `<span class="pz-ai-theme">· ${evidenceText(theme)}</span>` : ""}</div>` : ""}
      <div class="pz-ai-lead">${evidenceText(lead)}</div>
      ${items ? `<ul class="pz-ai-list">${items}</ul>` : ""}
      ${diff?.error ? '<button class="pz-diff-retry" type="button">重试</button>' : ""}
    </div>` : ""}
    ${puzzleDiagram(lesson?.diagram, dt, target.board.human_hand, !target.live)}
    ${target.live ? "" : puzzleGlossary(target, [lead, follow, target.practice_goal].join(" "))}
    ${meta?.actual ? `<div class="ms-origin-note">雀魂原局 · 实打 ${evidenceText(meta.actual)}</div>` : ""}
    </div></section>`;
}

function bindPuzzleEvidence(panel, focus) {
  const target = pzData;
  for (const row of panel.querySelectorAll("[data-compare]")) {
    row.onclick = () => {
      target._compareIdx = Number(row.dataset.compare);
      loadPuzzleLessonEvidence(target, getPickedOptionObj());
      renderPuzzleAnswer();
    };
    row.onkeydown = e => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        if (!e.repeat) row.click();
      }
    };
    if (focus?.dataset.compare === row.dataset.compare) row.focus({preventScroll:true});
  }
  const terms = [...panel.querySelectorAll("[data-term]")];
  for (const button of terms) {
    button.onclick = () => {
      target._term = button.dataset.term;
      terms.forEach(b => b.setAttribute("aria-pressed", String(b === button)));
      panel.querySelector(".pz-meaning").textContent = puzzleTermMeaning(target._term);
    };
    if (focus?.dataset.term === button.dataset.term) button.focus({preventScroll:true});
  }
  const retry = panel.querySelector(".pz-diff-retry");
  if (retry) retry.onclick = () => {
    delete target._evidence[lessonKey(target, getPickedOptionObj())];
    loadPuzzleLessonEvidence(target, getPickedOptionObj());
    renderPuzzleAnswer();
  };
}
