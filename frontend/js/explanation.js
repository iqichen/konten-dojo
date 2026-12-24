// Display weights only. Native grades use unrounded relative_pt.
const DISPLAY_UNITS_PER_PT = 17.76328491467708;
function puzzleDisplayWeight(loss) {
  return Math.exp(-loss / 0.85);
}

function puzzleWeightedOptions(target, pick) {
  const list = [...target.ranked];
  const extra = target.mode === "free" && pick && !list.some(o => actionKey(o) === actionKey(pick));
  if (extra) list.push(pick);
  if (target.live === true && list.length === 1) return list;
  // A free discard outside the top four changes the pool. Some old saves only have Q.
  if (!extra && list.every(o => Number.isFinite(o.rel_prob))) return list;
  const values = list.every(o => Number.isFinite(o.q)) ? list.map(o => o.q)
    : list.map(o => Number.isFinite(o.relative_pt) ? o.relative_pt * DISPLAY_UNITS_PER_PT : NaN);
  if (!values.length || !values.every(Number.isFinite)) return list;
  const max = Math.max(...values);
  const weights = values.map(value => puzzleDisplayWeight(max - value));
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
      if (rate && opp.deal_in_prob >= .001) {
        const loss = expanded && pointsText(opp.cond_loss_points);
        parts.push(name + rate + (loss ? " · 均损" + loss : ""));
      }
    }
    const loss = pointsText(o.conditional_loss);
    if (loss) parts.push("放铳均损 " + loss);
  }
  if (!expanded) return parts.join("　");
  const routes = [["riichi","立直"],["dama","默听"],["called","副露"]]
    .map(([k,label]) => [label,o.attack?.route_probs?.[k]]).filter(([,p]) => p >= .001 && rateText(p));
  if (routes.length) parts.push(routes.map(([name,p]) => name+"和 "+rateText(p)).join(" · "));
  return parts.join("　");
}

function puzzleRadar(target, choices, other) {
  const first = choices[0];
  if (target.model_tag !== SATORI_MODEL_TAG) return "";
  const axes = [
    ["speed","速","向听与进张",o => Number.isInteger(o.shanten) && Number.isInteger(o.ukeire) ? o.shanten+"向听 · "+o.ukeire+"枚" : ""],
    ["win","和","和牌概率",o => rateText(o.attack?.total_win_prob)],
    ["value","番","和牌均点与满贯潜力",o => [pointsText(o.attack?.expected_win_points),
      rateText(o.attack?.mangan_plus_prob) && "满贯以上 "+rateText(o.attack.mangan_plus_prob)].filter(Boolean).join(" · ")],
    ["safety","防","即时放铳安全度",o => rateText(o.p_deal_in_now)],
    ["control","避","避大铳与损失控制",o => o.p_deal_in_now === 0 ? "无即铳风险" : pointsText(o.conditional_loss)],
    ["shape","形","有效牌种与听口",o => Number.isInteger(o.ukeire_kinds) ? o.ukeire_kinds+"种" : ""],
  ];
  const valid = o => o?.radar_v === 3 && axes.every(([k]) => {
    const v = o.teaching_axes?.[k];
    return Number.isFinite(v) && v >= 0 && v <= 100;
  });
  if (!valid(first) || !valid(other)) return "";
  const spokes = axes.map(([key],i) => {
    const angle = i * 2 * Math.PI / axes.length;
    const point = r => [(105 + r*Math.sin(angle)).toFixed(2), (95 - r*Math.cos(angle)).toFixed(2)];
    const score = o => o.teaching_axes[key] / 100;
    return {point, score};
  });
  const differences = spokes.map(({score}, i) => ({i, delta:score(first) - score(other)}));
  const leaders = differences.filter(d => Math.abs(d.delta) >= .12)
    .sort((a,b) => Math.abs(b.delta) - Math.abs(a.delta)).slice(0,2);
  const seal = ([key, name, hint, rawValue], i) => {
    const detail = o => {
      const raw = rawValue(o);
      return o.teaching_axes[key] + " 分" + (raw ? " · "+raw : "");
    };
    hint += "｜首选 "+detail(first)+" / 对照 "+detail(other);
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
    <svg viewBox="0 -14 210 218" role="img" aria-label="首选 ${label(first)} 与 ${label(other)} 六维对比">
      <defs><radialGradient id="${gradient}" gradientUnits="userSpaceOnUse" cx="105" cy="95" r="72">
        <stop stop-color="#34d399" stop-opacity=".08"/>
        <stop offset="1" stop-color="#5eead4" stop-opacity=".34"/>
      </radialGradient></defs>
      <title>六维评分固定 0–100 分，越靠外越高。悬停各轴查看首选和对照。</title>
      <g fill="none" stroke="#96c6b5" stroke-opacity=".26">
        ${grid}<path d="${spokes.map(s => `M105 95L${s.point(72)}`).join("")}" stroke-opacity=".18"/>
      </g>
      ${layer(first,"#5eead4",false)}${layer(other,"#f5b95b",true)}
      <g text-anchor="middle">${axes.map(seal).join("")}</g>
    </svg></figure>`;
}

function rolloutProgress(completed) {
  return Math.min(500, Math.max(0, Number(completed) || 0));
}

function rolloutResult(target, moves) {
  if (target.rolloutPairs) return target.rolloutPairs[actionKey(moves[1])];
  const rows = moves.map(o => target.analysis?.[actionKey(o)]);
  if (!rows.every(Boolean)) return null;
  return {rows, n:target.n_rollouts ?? rows[0].n_rollouts,
    rollout_report:target.rollout_report, rollout_status:target.rollout_status};
}

const rolloutDrawers = new Set();

function toggleRolloutDrawer(button) {
  const open = button.getAttribute("aria-expanded") !== "true";
  button.setAttribute("aria-expanded", String(open));
  button.closest(".pz-validation").querySelector(".pz-extra").hidden = !open;
  if (open) rolloutDrawers.add(button.dataset.key);
  else rolloutDrawers.delete(button.dataset.key);
}

function rolloutPair(values, separator = " / ") {
  return values.map((value,i) => `<span class="${i ? "a" : "j"}">${evidenceText(value)}</span>`).join(separator);
}

function rolloutRoutes(moves, rows) {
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
  const groups = rows.map((r,i) => {
    const chips = tags(r).map(y =>
      `<span class="pz-yaku-chip ${i ? "ca" : "cj"}">${evidenceText(y.name)} <b>${evidenceText(y.pct)}%</b></span>`).join("");
    const title = parts.map(([label,k]) => label + " " + r[k] + "%").join(" · ");
    const bar = complete(r) ? `<div class="pz-outcomes" title="${title}" role="img" aria-label="${title}">
      ${parts.map(([,k,c]) => `<i style="flex:${r[k]};background:${c}"></i>`).join("")}</div>` : "";
    return `<div class="pz-route"><div title="${r.route_yaku?.length ? "听牌及和牌路线，未和牌按一个代表性和张估算" : "和牌役种"}">
      <b>${evidenceText(puzzleActionName(moves[i]))}</b>${chips}</div>${bar}</div>`;
  }).join("");
  const legend = rows.every(complete) ? parts
    .map(([name,k,c]) => `<span><i style="background:${c}"></i>${name} ${rows.map(r => Math.round(r[k])).join("/")}%</span>`).join("") : "";
  return `<div class="pz-routes">${groups}<div class="pz-outcome-key">${legend}</div></div>`;
}

function rolloutDrawer(target, moves, rows) {
  const extra = [["后续立直率","riichi_rate"],["后续副露率","call_rate"],["顺位上升","rank_up_rate"],
    ["顺位下降","rank_down_rate"],["流局听牌率","draw_tenpai_rate"]]
    .filter(([,k]) => rows.some(r => Number.isFinite(r[k])))
    .map(([name,k]) => `<div>${name} <b>${rolloutPair(rows.map(r => Number.isFinite(r[k]) ? r[k]+"%" : "—"))}</b></div>`).join("");
  if (!extra) return "";
  const key = JSON.stringify([!!target.live,target.puzzle_id,...moves.map(actionKey)]);
  const open = rolloutDrawers.has(key);
  return `<div class="pz-route-head"><button type="button" data-key="${evidenceText(key)}" aria-expanded="${open}" onclick="toggleRolloutDrawer(this)">立直与顺位</button></div>
    <div class="pz-extra" ${open ? "" : "hidden"}>${extra}</div>`;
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
    ? {html:"均 样本少", title:"和牌均点 样本少"}
    : subline("均", r => few(r) ? "样本少" : "+" + r.robust_win_pts));
  const loss = has("avg_deal_in_pts") && subline("均损", r => r.deal_ins < 10 ? "样本少" : "-" + r.avg_deal_in_pts);
  return metric("局均收支","robust_ev",{html:verdict, title:[verdict,c?.detail].filter(Boolean).join(" · ")},tone) +
    metric("和牌率","win_rate",win) + metric("放铳率","deal_in_rate",loss);
}

function instantPair(values) {
  return rolloutPair(values,'<span class="pz-divider">/</span>');
}

function winDistribution(moves) {
  const labels = ["立直·高打","立直·速和","默听和","副露·高打","副露·速攻"];
  const shortNames = ["立直·高","立直·速","默听","副露·高","副露·速"];
  const shares = moves.map(({attack}) => {
    const rows = [attack.riichi,attack.dama,attack.called];
    if (!rows.every(row => Array.isArray(row) && row.length === 6 &&
        row.every(v => Number.isFinite(v) && v >= 0))) return null;
    const [riichi,dama,called] = rows;
    const sum = row => row.reduce((a,b) => a+b,0);
    const bands = [sum(riichi.slice(3)),sum(riichi.slice(0,3)),sum(dama),
      sum(called.slice(2)),sum(called.slice(0,2))];
    const total = sum(bands);
    return total > 0 ? bands.map(v => 100*v/total) : null;
  });
  const legend = `<div class="pz-points-legend">${shortNames.map((name,j) =>
    `<span><i class="band-${j}"></i>${name}</span>`).join("")}</div>`;
  const names = moves.map(puzzleActionName);
  const nameWidth = Math.max(...names.map((name,i) => shares[i] ? name.length : 0));
  const lines = shares.map((values,i) => {
    if (!values) return "";
    const name = evidenceText(names[i]);
    const title = name+" · "+values.map((v,j) => labels[j]+" "+v.toFixed(2)+"%").join(" · ");
    const bar = `<div class="pz-outcomes" role="img" aria-label="${title}" title="${title}">
      ${values.map((v,j) => `<i class="band-${j}" style="flex:${v}" title="${labels[j]} ${v.toFixed(2)}%"></i>`).join("")}</div>`;
    return `<div class="pz-route"><b class="${i ? "a" : "j"}">${name}</b>${bar}</div>`;
  }).join("");
  return lines ? `<div class="pz-routes pz-points" style="--route-name-width:${nameWidth}em" aria-label="和牌路线分布">${lines}${legend}</div>` : "";
}

function signedPoints(value) {
  if (!Number.isFinite(value)) return "—";
  const n = Math.round(value);
  return (n >= 0 ? "+" : "") + n;
}

function nativePt(value) {
  return Number.isFinite(value) ? value.toFixed(3)+" pt" : "—";
}

function tenpaiLabel(move) {
  const missing = move?.no_yaku_waits;
  if (!Array.isArray(missing) || !missing.length || !Array.isArray(move.waits)) return "听牌";
  return move.waits.every(p => missing.includes(p)) ? "无役听牌" : "片和";
}

function outcomePanel(moves, pickedBest = false) {
  if (!moves.every(m => m.radar_v === 3 && m.attack)) return {body:"", routes:""};
  const pair = fn => instantPair(moves.map(fn));
  const cell = (name,main,note,hint) => `<div class="pz-public-metric" title="${evidenceText(hint)}">
    <div>${name}</div><strong>${main}</strong><small>${note}</small></div>`;
  const ref = moves[1] || moves[0];
  const ledger = ref.ledger_vs_best;
  const flip = pickedBest && moves.length > 1;
  const sum = side => {
    const eff = ledger?.[side+"_eff"], val = ledger?.[side+"_val"];
    return Number.isFinite(eff) && Number.isFinite(val) ? (flip ? -1 : 1) * (eff + val) : NaN;
  };
  const attack = sum("attack"), defense = sum("defense");
  const net = attack + defense;
  const value = Number.isFinite(net) ? (Math.round(net) === 0 ? "0" : signedPoints(net))+"点"
    : !moves[1] && ref.relative_pt === 0 ? "0点" : "—";
  const shape = m => ["dahai","reach"].includes(m.mjai_type) && Number.isInteger(m.shanten) && m.shanten >= 0 ? m.shanten : null;
  const shanten = m => shape(m) === null ? "—" : m.shanten ? m.shanten+"向听" : tenpaiLabel(m);
  const waits = m => shape(m) === 1 && Number.isFinite(m.avg_tenpai_waits);
  const kind = m => shape(m) === null ? "" : waits(m) ? "均待" : m.shanten ? "进张" : "待牌";
  const common = moves.every(m => kind(m) === kind(ref)) ? kind(ref) : "";
  const count = m => waits(m) ? m.avg_tenpai_waits.toFixed(1) : Number.isInteger(m.ukeire) ? m.ukeire : "—";
  const shapeText = m => kind(m) ? kind(m)+" "+count(m)+"枚" : "—";
  const detail = common ? common+" "+pair(count)+"枚" : moves.some(kind)
    ? `<span class="pz-mixed-shape">${pair(shapeText)}</span>` : "—";
  const tone = n => Math.round(n) > 0 ? "positive" : Math.round(n) < 0 ? "negative" : "neutral";
  const part = n => `<span class="${tone(n)}">${signedPoints(n)}</span>`;
  const threats = moves.map(m => puzzleActionName(m)+" "+moveEvidence(m,true)).join(" ｜ ");
  const body = cell("攻防净差",`<span class="${tone(net)}">${value}</span>`,
      "攻 "+part(attack)+" · 防 "+part(defense),(flip ? "相对对照 · " : "相对首选 · ")+value) +
    cell("和牌率",pair(m => rateText(m.attack.total_win_prob) || "—"),
      "均 "+pair(m => m.attack.expected_win_points > 0 ? signedPoints(m.attack.expected_win_points) : "—"),"和牌平均打点") +
    cell("即铳率",pair(m => rateText(m.p_deal_in_now) || "—"),
      "均损 "+pair(m => hasImmediateRisk(m) && m.conditional_loss > 0 ? signedPoints(-m.conditional_loss) : "—"),threats) +
    cell("向听数",pair(shanten),detail,"一向听平均待牌枚数 · "+moves.map(shapeText).join(" / "));
  return {body, routes:winDistribution(moves)};
}

function rolloutNotice(target, rows) {
  const report = target.rollout_report;
  const comparison = target.rollout_status ?? report?.comparison ?? report?.uncertainty ?? rows[1]?.comparison ?? report;
  const status = comparison?.status ?? comparison;
  const flagged = key => status === key || comparison?.[key] || report?.[key];
  if (flagged("truncated") || rows.some(r => r.truncated)) return "部分模拟达到步数上限";
  if (flagged("insufficient_samples")) return "配对样本不足";
  if (status === "limited" || status === "unavailable") return comparison.summary || "配对结果不足以判断高下";
  return "";
}

function rolloutCard(target, moves, labels) {
  const running = target.analysis_status === "computing";
  const result = running ? null : rolloutResult(target, moves);
  const scope = evidenceText((running && target.simulatedPair) || moves.map(puzzleActionName).join(" vs "));
  const canStart = target.puzzle_id && moves.length >= 2;
  if (!result && !canStart && !running) return "";
  const button = `<button type="button" class="pz-deep-btn${running ? " running" : ""}"
    title="${scope}" aria-label="${running ? "取消模拟" : "模拟500盘"} ${scope}" id="${target.live ? "playDeepBtn" : "pzDeepBtn"}"
    onclick="triggerDeepRollout(${!!target.live})">${running ? "取消" : "开始推演"}</button>`;
  const card = content => `<section class="pz-validation" aria-label="推演">${content}</section>`;
  if (running) {
    const completed = rolloutProgress(target.analysis_completed);
    return card(`<div class="pz-sim-head"><b>500盘推演中</b><span role="status">${completed} / 500</span></div>
      <div class="pz-sim-progress"><div class="pz-sim-progress-fill" style="width:${completed / 5}%"></div></div>
      <div class="pz-sim-head"><small>${scope}</small>${button}</div>`);
  }
  const start = canStart && result?.n !== 500 ? `<div class="pz-sim-head">
    <div><b>500盘推演</b><small>${scope} · 对比后续做牌路线、役种与局终结局</small></div>${button}</div>` : "";
  if (!result) return card(start);
  const {rows, n} = result;
  const b = rows[1];
  const pair = [b?.paired_baseline_better_pct,b?.paired_tie_pct,b?.paired_selected_better_pct];
  const summary = n >= 200 && pair.every(Number.isFinite)
    ? `<span title="同一局面下首选相对第二手的配对胜平负">胜${pair[0]} / 平${pair[1]} / 负${pair[2]}%</span>` : "";
  const notice = rolloutNotice(result, rows);
  const title = Number.isInteger(n) && n > 0 ? n + "盘推演" : "推演结果";
  return card(`${start}<div class="pz-sim-head"><b>${title} · 做牌路线与结局</b>${summary}</div>
    ${notice ? `<small role="status">${evidenceText(notice)}</small>` : ""}
    ${rolloutRoutes(moves, rows)}
    <div class="pz-public-box">${rolloutMetrics(rows,labels,n)}</div>
    ${rolloutDrawer(target, moves, rows)}`);
}

function publicEvidence(target, pick, radar = "", other, hasLesson = false) {
  if (!target.analysis && !target.puzzle_id && !radar && !target.ranked[0]?.attack &&
      !(target.live && (hasLesson || other))) return "";
  const first = target.ranked[0];
  const second = !target.live && other ? other
    : pick && actionKey(pick) !== actionKey(first) ? pick
    : target.ranked.find(o => o.is_contrast) || target.ranked[1] || null;
  const moves = second ? [first, second] : [first];
  const key = moves.map(o => `<span>${evidenceText(puzzleActionName(o))}</span>`).join("");
  const labels = moves.map((o,i) => (i ? (actionKey(o) === actionKey(pick) ? "你选 " : o === target.ranked[1] ? "次选 " : "对照 ") : "首选 ") + evidenceText(puzzleActionName(o)));
  const live = target.live === true;
  const detailFolded = detailHidden(target);
  const foldBtn = live ? `<button type="button" class="live-fold live-detail-fold" onclick="toggleLiveDetail()"
    aria-expanded="${!detailFolded}" aria-label="${detailFolded ? "展开" : "收起"}详情">${detailFolded ? "▸" : "▾"}</button>` : "";
  const {body, routes} = detailFolded ? {body:"", routes:""} : outcomePanel(moves, pick && actionKey(pick) === actionKey(first));
  return `<section class="pz-comparison" aria-label="对比，${labels.join(" / ")}">
    <div class="pz-comparison-head"><div class="pz-legend">${key}</div>${foldBtn}</div>
    ${radar && !detailFolded ? radar : ""}
    ${body ? `<div class="pz-public-box" role="group" aria-label="即时，${labels.join(" / ")}">${body}</div>` : ""}
    ${routes}
    ${rolloutCard(target, moves, labels)}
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
    <b>${evidenceText(formatModelName(target.model_tag))} 推荐度</b>
    ${defensive && !folded ? '<span class="pz-topic">防守合理</span>' : live ? "" : "<span>点击对比</span>"}
    ${live ? `<button type="button" class="live-fold" onclick="toggleLiveCoach()"
      aria-expanded="${!folded}" aria-label="${folded ? "展开" : "收起"}推荐选项">${folded ? "▸" : "▾"}</button>` : ""}
  </div>`;
}

function puzzleScores(target, choices, pick, other, dt, diff) {
  const defensive = target.live ? target.defensive_ok : assessPuzzleChoice(target, pick).defensive_ok;
  const heading = `<div class="pz-scores" role="group" aria-label="${evidenceText(formatModelName(target.model_tag))} 对各选项的评价">
    ${scoreHeading(target, defensive)}`;
  if (target.live === true && liveFolded) return heading + "</div>";
  const taught = other;
  const hasTile = o => o.pai && /^(?:[1-9][mps]|5[mps]r|[ESWNPFC])$/.test(o.pai);
  const isDiscard = o => hasTile(o) && ["dahai", "reach"].includes(o.mjai_type);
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
    const grade = puzzleGrade(o);
    const weightLoss = grade ? -o.relative_pt * DISPLAY_UNITS_PER_PT : choices[0].q - o.q;
    const width = Number.isFinite(weightLoss) ? 100 * puzzleDisplayWeight(Math.max(0, weightLoss)) : 0;
    const an = target.analysis?.[actionKey(o)];
    const key = !i ? "ai" : actionKey(taught) === actionKey(o) ? "user" : null;
    const sh = o.shanten ?? an?.shanten ?? (key && diff?.[key + "_shanten"]);
    const count = o.ukeire ?? an?.ukeire ?? (key && diff?.[key + "_ukeire"]);
    const isCut = isDiscard(o);
    let shape = "";
    if (isCut && !target._missingTable && Number.isInteger(sh) && sh >= 0 && Number.isInteger(count)) {
      const furiten = !sh && key && diff?.[key + "_furiten"];
      const label = tenpaiLabel(target.discard_previews?.[o.pai] ?? o);
      const status = furiten ? (label === "听牌" ? "振听" : "振听·" + label) : label;
      shape = sh ? `${sh}向听·${count}枚` : `${status}·余${count}枚`;
    }
    const control = i && !target.live ? `role="button" tabindex="0" data-compare="${actionKey(o)}" aria-pressed="${other === o}"` : "";
    return `<div class="pz-score-row pz-choice ${grade}${i === 0 ? " first" : ""}${mine ? " mine" : ""}" ${control}>
      <div class="pz-score-action"><span class="pz-score-tile">
        ${letter ? `<small>${evidenceText(letter)}</small>` : ""}${tile}<b>${evidenceText(action)}</b></span>
        ${tag ? `<em>${tag}</em>` : ""}</div>
      <div class="pz-score-weight">
        <span class="pz-score-info"><span class="pz-score-shape">${shape}</span></span>
        <span class="pz-score-grade ${grade}">${puzzleGradeLabel(grade)}</span>
        <strong>${percent == null ? "—" : percent + "%"}</strong>
        <span class="pz-score-track" aria-hidden="true"><i style="width:${width}%"></i></span>
      </div>
    </div>`;
  });
  return heading + rows.join("") + "</div>";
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
      const real = g.map(p => {
        const tile = r.dead?.includes(p) ? `<span class="pz-dead" title="已见尽">${face(p)}</span>` : face(p);
        return waiting && r.no_yaku_waits?.includes(p)
          ? `<span class="pz-no-yaku">${tile}<small>无役</small></span>` : tile;
      });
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
  const first = target.ranked[0];
  const pair = actionKey(first) + "::" + actionKey(comparisonMove(target, pick));
  return ["dahai", "reach"].includes(first.mjai_type) ? pair : pair + "::" + actionKey(pick);
}

function detailHidden(target) {
  return target.live === true && typeof liveDetailFolded !== "undefined" && liveDetailFolded;
}

function puzzleDiffCard(target, pick, dt, diff) {
  const detailFolded = detailHidden(target);
  const choices = puzzleDisplayList(target, pick);
  const other = comparisonMove(target, pick, choices);
  const lesson = diff?.explanation || diff?.call;
  const rawLead = lesson?.tip?.lead || lesson?.summary || (target._missingTable ? "存档缺少完整牌面。"
    : diff === null ? "正在核对牌形…" : diff?.error ? "未能核对牌形。" : "");
  const radar = detailFolded ? "" : puzzleRadar(target, choices, other);
  const head = `<section class="pz-diff-card"><div class="pz-diff-bar">
    ${puzzleScores(target, choices, pick, other, dt, diff)}
    ${publicEvidence(target, pick, radar, other, rawLead || lesson?.diagram)}`;
  if (detailFolded) return head + "</div></section>";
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
  return `${head}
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
