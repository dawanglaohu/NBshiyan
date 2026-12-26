function handBody(){
  var tasks = DT.tasks || [];
  var BL = batchLayers(), lv = BL.lv, by = BL.by;
  var critMap = criticalIds(), landedMap = {};
  tasks.forEach(function(t){ landedMap[t.id] = isLanded(t.id); });

  var N = laneCount(), mode = schedMode();
  var S = computeSchedule({windowCount: N, mode: mode});
  var done = S.metrics.landed;
  var doing = S.activeTasks;
  var recheck = tasks.filter(function(t){ return stOf(t.id) === "recheck"; });
  var bridgeOn = (typeof isBridgeOnline === "function" && isBridgeOnline());
  var nextAll = S.readyCandidateIds || [];
  var nextParallel = S.readyParallelIds || [];
  var nextIds = {};
  nextParallel.forEach(function(id){ nextIds[id] = 1; });

  var say = formatHandoffSummary(S, N, doing, recheck, 6);

  var h = '<div class="kick">' +
    '<button class="cp big" data-kind="kick">复制开工总提示词</button>' +
    "<p>先把这条发给写代码的模型，一次性交代文档位置、技术栈、分支规矩和开工顺序。" +
    "之后按下面的顺序派活：复制「实施」发过去（状态自动推到进行中），它交活后复制同一行的「审查」做验收" +
    "（自动推到审查中）；合并后运行refresh-runtime核验GitHub事实，再刷新阅读器；本地点击不能产生已落地记录。" +
    "「查 bug」是独立一步，不改状态：某一层落地前想再扫一遍、或一批任务落地后想查跨模块的接缝，点它。</p>" +
    '<button class="cp big bug" data-kind="bugall" title="查已落地任务之间的接缝：接口两侧、共用约定、跨任务状态">查全项目 bug</button></div>' +
    '<div class="hnow"><span class="bar"><i style="width:' +
      (tasks.length ? Math.round(100 * done / tasks.length) : 0) + '%"></i></span>' +
      '<span class="txt">' + say + "</span>" +
      '<button class="rs" data-act="reset">重置进度</button></div>' +
    (typeof renderBridgeBar === "function" ? renderBridgeBar(S) : "");

  function shortPathTail(p){
    var s = String(p || "");
    var parts = s.split("/").filter(Boolean);
    if(parts.length > 2) s = parts.slice(-2).join("/");
    return s.length > 24 ? ("…" + s.slice(-22)) : s;
  }

  function resolveTaskPillState(taskId, st, isFileLanded){
    if(isFileLanded || !bridgeOn) return {cls: "st", text: ST_TEXT[st]};
    var r = typeof taskActiveRun === "function" ? taskActiveRun(taskId) : null;
    if(r){
      var ph = r.phase;
      if(ph === "preparing" || ph === "running" || ph === "verifying"){
        return {cls: "st is-live", text: (r.role === "review" ? ST_TEXT.review : (ST_TEXT[st] || ST_TEXT.doing))};
      }
      if(ph === "timed_out") return {cls: "st st-halted st-timeout", text: "已超时"};
      if(ph === "stalled" || ph === "failed" || ph === "stopped" || ph === "interrupted") return {cls: "st st-halted st-failed", text: "已中断"};
      if(ph === "needs_attention") return {cls: "st st-halted st-attn", text: "待接管"};
    }
    if(st === "doing" || st === "review"){
      return {cls: "st st-idle", text: ST_TEXT[st]};
    }
    return {cls: "st", text: ST_TEXT[st]};
  }

  function renderTaskRow(t, cpInfo){
    var id = esc(t.id), st = stOf(t.id), wait = waitingOn(t), landed = !!landedMap[t.id];
    var fLanded = fileLanded(t.id), pill = resolveTaskPillState(t.id, st, fLanded);
    var tInfo = S.tasksById[t.id] || null;
    var ul = landed ? {count:0,totalCount:0,direct:[]} : unlockStats(t.id, landedMap);
    var cd = landed ? {file:[],dir:[]} : conflictDetails(t.id, landedMap);
    var adm = landed ? {allowed:false,reasons:[]} : admission(t.id);
    var sched = !landed ? (tInfo || bridgeSchedInfo(t.id, adm)) : null;
    var stackOn = stackParent(t.id) || (sched && sched.stackParentTask) || null;
    var stackPrNum = parentPr(t.id) || (sched && sched.stackParentPr) || null;
    var deep = stackParent(t.id) ? stackReminder(t.id) : (sched && sched.stackRemind ? {depth: sched.stackDepth, chain: sched.stackChain || [t.id]} : null);
    var br = (!landed && st === "todo" && !stackOn && !(bridgeOn && sched && sched.bridgeAllowed)) ? blockerReasons(t.id, adm) : [];
    var elap = stateElapsed(t.id);
    var cls = "htask " + st + (nextIds[t.id] ? " now" : "") + (typeof kbFocusId !== "undefined" && kbFocusId === t.id ? " kb-focus" : "");
    var tokHint = '<span class="tok-hint" title="估算上下文输入（实施/审查）">~' +
      (Math.max(1, Math.round(estimateRoleTokens('impl', t.id) / 100)) / 10) + 'k/' +
      (Math.max(1, Math.round(estimateRoleTokens('review', t.id) / 100)) / 10) + 'k</span>';
    var row = '<div class="' + cls + '" data-t="' + id + '">' +
      (fLanded
        ? '<button class="' + pill.cls + '" disabled title="已核验GitHub MERGED事实；通过refresh-runtime更新状态">'
        : '<button class="' + pill.cls + '" data-act="st" title="记录执行意图：进行中或审查中；落地状态来自GitHub核验">') +
        pill.text + "</button>" +
      '<span class="depth">L' + (lv[t.id] != null ? lv[t.id] + 1 : 1) + "</span>" +
      (!landed && tInfo && tInfo.lane != null
        ? '<span class="lane-tag" title="窗口预测分配在窗口 ' + tInfo.lane + '（预计 ' + tInfo.start + 'd → ' + tInfo.end + 'd）">窗' + tInfo.lane + "</span>" +
          (cpInfo && cpInfo.waveCount > 1 && tInfo.wave > 0
            ? '<span class="wave-tag" title="本检查点第 ' + tInfo.wave + ' 执行波次">波' + tInfo.wave + "</span>"
            : "")
        : "") +
      '<span class="hid"><button class="chip" data-id="' + id + '">' + id + "</button></span>" +
      '<span class="htt" title="' + esc(t.title) + '">' + esc(t.title) + "</span>" +
      (critMap[t.id] ? '<span class="crit-tag" title="关键路径任务">★ 关键</span>' : "") +
      (!landed && ul.count ? '<span class="unlock-tag" title="落地后直接解锁：' + esc(ul.direct.join("、")) +
        (ul.totalCount > ul.count ? "（共影响 " + ul.totalCount + " 项）" : "") + '">解锁 ' + ul.count + "</span>" : "") +
      (elap ? '<span class="elap" title="进入当前状态时长">' + esc(elap) + "</span>" : "");
    if(!landed && tInfo && tInfo.waveDeferral){
      var df = tInfo.waveDeferral;
      if(df.clashWith){
        var blockerInfo = S.tasksById[df.clashWith];
        var fShort = (df.files || []).slice(0, 2).map(shortPathTail).join(", ");
        var fFull = (df.files || []).join(", ");
        if(blockerInfo && blockerInfo.mergeReady){
          row += '<button type="button" class="defer-tag merge" data-act="swimjump" data-task="' + esc(df.clashWith) + '" title="点击定位到前序波次 ' + esc(df.clashWith) + ' 确认合并，立即释放 ' + esc(fFull) + '">🔀 等 ' + esc(df.clashWith) + ' 合并' + (fShort ? ' · ' + esc(fShort) : '') + "</button>";
        } else {
          row += '<span class="defer-tag" title="与本批前序波次 ' + esc(df.clashWith) + ' 同改 ' + esc(fFull) + '，需错峰推进">⚡ 接 ' + esc(df.clashWith) + ' 后' + (fShort ? ' · ' + esc(fShort) : '') + "</span>";
        }
      } else if(df.depOn){
        row += '<span class="defer-tag" title="依赖同检查点内前置任务 ' + esc(df.depOn) + '">↳ 批内等 ' + esc(df.depOn) + "</span>";
      }
    }
    if(!landed && cd.file.length){
      var fullFile = cd.file.map(function(x){
        return x.taskId + "(" + x.paths.join(", ") + (x.wiring ? "·接线" : "") + ")";
      }).join("；");
      var firstP = cd.file[0].paths[0] || "";
      var brief = shortPathTail(firstP);
      row += '<span class="cls" title="' + esc(fullFile) + '">✕ 同文件 ' + esc(cd.file.map(function(x){ return x.taskId; }).slice(0, 3).join("、")) +
           (brief ? " · " + esc(brief) : "") + "</span>";
    } else if(!landed && cd.dir.length){
      var fullDir = cd.dir.map(function(x){ return x.taskId + "(" + x.dirs.join(", ") + ")"; }).join("；");
      row += '<span class="cls soft" title="' + esc(fullDir) + '">△ 同目录 ' + esc(cd.dir.slice(0, 3).map(function(x){ return x.taskId; }).join("、")) + "</span>";
    }
    if(stackOn){
      row += '<span class="wait" title="' + (deep ? "栈深提醒：" + esc(deep.chain.join(" ← ")) + "。下层每次变动，上面各层都要依次 rebase" : "接在开放 PR 上起步，不等前置合并") +
           '">栈上 #' + stackPrNum + "（接 " + esc(stackOn) + "）" + (deep ? " · 第 " + deep.depth + " 层" : "") + "</span>";
    } else if(!landed && st === "todo" && br.length){
      row += '<button class="reason-btn" data-act="reasontoggle" type="button">' + esc(br[0].label) +
           (br.length > 1 ? " +" + (br.length - 1) : "") + '</button>' +
           '<div class="reason-detail" hidden>' + br.map(function(r){ return "<span>" + esc(r.label) + "</span>"; }).join("；") + "</div>";
    } else if(st === "todo" && wait.length){
      row += '<span class="wait">等 ' + esc(wait.join("、")) + "</span>";
    }
    row += '<span class="hd">' + (t.est ? t.est + "d" : "—") + "</span>" + tokHint +
      '<div class="htask-acts">' +
      (typeof renderTaskRoutePill === "function" ? renderTaskRoutePill(t.id, st, landed) : "") +
      (typeof renderTaskDispatchBtns === "function" ? renderTaskDispatchBtns(t.id, st, adm, landed, sched) : "") +
      '<button class="cp" data-kind="impl" data-task="' + id + '"' +
        (!adm.allowed ? ' disabled title="' + esc(adm.reasons.map(function(r){return r.code+': '+JSON.stringify(r.missing)+(r.hint?'（'+r.hint+'）':'');}).join('；')).replace(/"/g, "&quot;") + '"' : "") + ">" + (bridgeOn ? "复制实施" : "实施") + "</button>" +
      '<button class="cp" data-kind="review" data-task="' + id + '"' + roleButtonAttrs('review',t.id) + (st === "recheck" ? ' title="已落地任务被文档补丁标为待复验：复制复验提示词，核当前pass记录后confirm-revalidation清除对应标记"' : '') + '>' + (bridgeOn ? "复制审查" : "审查") + '</button>' +
      ((st === "doing" || st === "review" || st === "recheck") ? '<button class="cp" data-kind="resume" data-task="' + id + '"' + roleButtonAttrs('resume',t.id) + ' title="' + (st === "recheck" ? "继续复验：沿用本次复验的工作树与 PR（若有）" : "沿用原分支和 PR，只处理补丁与返工条目") + '">' + (bridgeOn ? "复制续做" : "续做") + '</button>' : '') +
      '<button class="cp bug" data-kind="bug" data-task="' + id + '"' + roleButtonAttrs('bug',t.id) + '>' + (bridgeOn ? "复制查bug" : "查 bug") + '</button>' +
      '</div>' +
      (typeof renderTaskExtras === "function" ? renderTaskExtras(t.id, st) : "") +
      '</div>';
    return row;
  }

  var openMap = batchOpenMap();
  var readySet = {};
  nextAll.forEach(function(id){ readySet[id] = 1; });
  var V = resolveVisibleBatches(S);

  function renderRepairRow(t){
    var id = esc(t.id), st = stOf(t.id), wait = waitingOn(t), rLanded = !!landedMap[t.id];
    var rFLanded = fileLanded(t.id), rPill = resolveTaskPillState(t.id, st, rFLanded);
    var rAdm = rLanded ? {allowed:false,reasons:[]} : admission(t.id);
    var tInfoR = S.tasksById[t.id] || (!rLanded ? bridgeSchedInfo(t.id, rAdm) : null);
    var rCls = "htask " + st + (nextIds[t.id] ? " now" : "") + (typeof kbFocusId !== "undefined" && kbFocusId === t.id ? " kb-focus" : "");
    return '<div class="' + rCls + '" data-t="' + id + '">' +
      (rFLanded ? '<button class="' + rPill.cls + '" disabled title="已记录落地">' : '<button class="' + rPill.cls + '" data-act="st">') +
      rPill.text + "</button>" +
      (!rLanded && tInfoR && tInfoR.lane != null ? '<span class="lane-tag">窗' + tInfoR.lane + "</span>" : "") +
      '<span class="hid"><button class="chip" data-id="' + id + '">' + id + "</button></span>" +
      '<span class="htt" title="' + esc(t.title) + '">' + esc(t.title) + " <small>第 " + esc(t.sourceBatch) + " 批 · " + esc(t.severity || "") + "</small></span>" +
      (st === "todo" && wait.length ? '<span class="wait">等 ' + esc(wait.join("、")) + "</span>" : "") +
      '<span class="hd">' + (t.est ? t.est + "d" : "—") + "</span>" +
      '<div class="htask-acts">' +
      (typeof renderTaskRoutePill === "function" ? renderTaskRoutePill(t.id, st, rLanded) : "") +
      (typeof renderTaskDispatchBtns === "function" ? renderTaskDispatchBtns(t.id, st, rAdm, rLanded, tInfoR) : "") +
      '<button class="cp" data-kind="impl" data-task="' + id + '"' + (!rAdm.allowed ? ' disabled title="' + esc(implLockTitle(t.id)).replace(/"/g, "&quot;") + '"' : "") + ">" + (bridgeOn ? "复制实施" : "实施") + "</button>" +
      '<button class="cp" data-kind="review" data-task="' + id + '"' + roleButtonAttrs("review", t.id) + ">" + (bridgeOn ? "复制审查" : "审查") + "</button>" +
      ((st === "doing" || st === "review" || st === "recheck") ? '<button class="cp" data-kind="resume" data-task="' + id + '"' + roleButtonAttrs("resume", t.id) + ">" + (bridgeOn ? "复制续做" : "续做") + "</button>" : "") +
      '<button class="cp bug" data-kind="bug" data-task="' + id + '"' + roleButtonAttrs("bug", t.id) + ">" + (bridgeOn ? "复制查bug" : "查 bug") + "</button>" +
      "</div>" +
      (typeof renderTaskExtras === "function" ? renderTaskExtras(t.id, st) : "") +
      "</div>";
  }

  var foldRun = [];
  function flushFoldRun(){
    if(!foldRun.length) return;
    var firstCp = foldRun[0], lastCp = foldRun[foldRun.length - 1];
    var fIdx = firstCp.batchIndex, lIdx = lastCp.batchIndex;
    var taskSum = foldRun.reduce(function(acc, c){
      return acc + c.totalTasks + ((V.repairsByBatch[c.batchIndex] || []).length);
    }, 0);
    var allLandedAndWrapped = foldRun.every(function(c){
      var rc = batchRecord(c.batchIndex);
      return batchComplete(c.batchIndex) && rc && (rc.verdict === "clean" || rc.verdict === "fixed");
    });
    var prefixLbl = (lIdx < V.fromIdx || allLandedAndWrapped) ? "已收口" : "后续";
    var rangeLbl = fIdx === lIdx ? esc(firstCp.id) : (esc(firstCp.id) + " … " + esc(lastCp.id));
    h += '<div class="hbatch-fold" data-act="viewexpand" data-from="' + fIdx + '" data-to="' + lIdx + '" title="点击将该段检查点并入统一视域">' +
      "<span>▸ " + prefixLbl + " <b>" + rangeLbl + "</b>（" + foldRun.length + " 批 · " + taskSum + " 项）</span>" +
      '<span>并入视域 ▸</span></div>';
    foldRun = [];
  }

  S.checkpoints.forEach(function(cp){
    var k = cp.batchIndex;
    if(!V.visibleSet[k]){
      foldRun.push(cp);
      return;
    }
    flushFoldRun();
    var g = by[k] || [];
    var cpRepairs = V.repairsByBatch[k] || [];
    var d = Math.round(g.reduce(function(s, x){ return s + (x.est||0); }, 0) * 10) / 10;
    var gd = cp.landedCount;
    var gDoing = g.filter(function(t){ return stOf(t.id) === "doing"; }).length;
    var gReview = g.filter(function(t){ return stOf(t.id) === "review" || stOf(t.id) === "waiting_merge"; }).length;
    var full = batchComplete(k), rec = full ? batchRecord(k) : null;
    var notLanded = g.filter(function(t){ return !isLanded(t.id); }).map(function(t){ return t.id; });
    var hasActiveRun = bridgeOn && (g.some(function(t){ return !!taskActiveRun(t.id); }) || cpRepairs.some(function(t){ return !!taskActiveRun(t.id); }) || !!taskActiveRun("batch:" + k));
    var hasPendingRepair = cpRepairs.some(function(t){ return !isLanded(t.id); });
    var isOpen = openMap[String(k)] != null ? !!openMap[String(k)]
      : (gDoing + gReview > 0 || hasActiveRun || hasPendingRepair || cp.mergeToUnblock.length > 0 || g.some(function(t){ return !!readySet[t.id]; }));
    var cnt = [];
    if(gd) cnt.push("已落地 " + gd + "/" + g.length);
    if(gDoing) cnt.push("进行中 " + gDoing);
    if(gReview) cnt.push("审查/待合 " + gReview);
    if(cpRepairs.length) cnt.push("返工 " + cpRepairs.filter(function(t){ return !isLanded(t.id); }).length + "/" + cpRepairs.length);
    var mergeBadge = cp.mergeToUnblock.length
      ? '<button type="button" class="cnt merge-alert" data-act="swimjump" data-task="' + esc(cp.mergeToUnblock[0].id) + '" title="点击展开并定位到待合并任务行，确认合并即可释放冲突文件与下游依赖">🔀 待合并 ' +
        esc(cp.mergeToUnblock.slice(0, 2).map(function(m){ return m.id + (m.unblockCount ? "(解锁" + m.unblockCount + ")" : ""); }).join("、")) +
        (cp.mergeToUnblock.length > 2 ? " 等" + cp.mergeToUnblock.length + "项" : "") + "</button>"
      : "";
    var onlineWrapBtn = typeof renderOnlineBatchWrapupBtn === "function" ? renderOnlineBatchWrapupBtn(k, full, rec, notLanded) : "";
    var onlineWrapStrip = typeof renderBatchWrapupRunStrip === "function" ? renderBatchWrapupRunStrip(k) : "";
    h += '<div class="hbatch' + (isOpen ? " open" : "") + '" data-batch="' + k + '"><h5>' +
         '<span class="tg" data-act="batchtoggle" data-batch="' + k + '" title="点一下折叠或展开这一批"><span class="tri">' + (isOpen ? "▾" : "▸") + "</span>" +
         "第 " + (k+1) + " 批 (" + esc(cp.id) + ") · " + g.length + " 个任务 · " + d + " 人天" +
         (cp.waveCount > 1 ? " · 分 " + cp.waveCount + " 个无冲突波次" : "") + " · " +
         (k === 0 ? "无任务依赖，执行前核验当前准入" : (HO.wrapupGate === "strict" ? "前置全部落地后可开始；紧邻上一批落齐时须收口" : HO.wrapupGate !== false ? "前置全部落地后可开始；上一批收口为open且有未落地S1返工时锁" : "前置全部落地后可开始")) +
         (rec ? " · " + esc(batchLabel(rec, k)) : full ? " · 可收口" : "") + "</span>" +
         mergeBadge +
         (cnt.length ? '<span class="cnt">' + cnt.join(" · ") + "</span>" : "") +
         onlineWrapBtn +
         '<button class="cp batch" data-kind="batch" data-batch="' + k + '"' +
         (full ? ' title="' + (rec ? "再收口一次：把整批重新验一遍，记录文件新开一份" : "复制收口提示词：整批做小结、跑测试、查批内与跨批接缝，写记录并走一条 PR") + '"'
               : ' disabled title="还有 ' + notLanded.length + ' 个未落地：' + esc(notLanded.slice(0, 12).join("、") + (notLanded.length > 12 ? "…" : "")) + '"') +
         ">" + (bridgeOn ? "复制收口" : (rec ? "再收口一次" : "批次收口")) + "</button></h5>" +
         onlineWrapStrip +
         '<div class="hbody"' + (isOpen ? "" : " hidden") + ">";
    if(cp.waves.length){
      cp.waves.forEach(function(w){
        var wRows = w.taskIds.map(function(tid){ return renderTaskRow(taskById(tid), cp); }).join("");
        if(cp.waveCount > 1){
          var wNote = w.wave === 1
            ? (w.taskIds.length + " 项无同批文件冲突，按窗口预测顺序并发推进")
            : (w.taskIds.length + " 项错峰波次（等前序波次释放共享文件或批内前置后自动补位）");
          h += '<div class="hwave" data-wave="' + w.wave + '"><div class="hwave-hd"><span class="wb">波 ' + w.wave + "</span><span>" + esc(wNote) + "</span></div>" + wRows + "</div>";
        } else {
          h += wRows;
        }
      });
      if(cp.landedIds.length){
        var lRows = cp.landedIds.map(function(tid){ return renderTaskRow(taskById(tid), cp); }).join("");
        h += '<div class="hwave"><div class="hwave-hd"><span class="wb ok">已落地</span><span>' + cp.landedIds.length + " 项已核验 MERGED</span></div>" + lRows + "</div>";
      }
    } else {
      h += cp.landedIds.map(function(tid){ return renderTaskRow(taskById(tid), cp); }).join("");
    }
    if(cpRepairs.length){
      var pendingRepCnt = cpRepairs.filter(function(t){ return !isLanded(t.id); }).length;
      h += '<div class="hwave repair-inline" data-repair-source="' + (k + 1) + '"><div class="hwave-hd"><span class="wb">收口返工</span><span>批次收口返工 · 总数 ' + cpRepairs.length + " · 待落地 " + pendingRepCnt + " · 已落地 " + (cpRepairs.length - pendingRepCnt) + "</span></div>" +
        cpRepairs.map(renderRepairRow).join("") + "</div>";
    }
    h += "</div></div>";
  });
  flushFoldRun();

  if(V.orphanRepairs.length){
    var orphans = V.orphanRepairs;
    h += '<div class="hbatch open repair" data-batch="repair"><h5><span class="tg"><span class="tri">▾</span>' +
         "批次收口返工 · 总数 " + orphans.length + " · 待落地 " + orphans.filter(function(t){return !isLanded(t.id);}).length + " · 已落地 " + orphans.filter(function(t){return isLanded(t.id);}).length + '</span></h5><div class="hbody">' +
         orphans.map(renderRepairRow).join("") +
         "</div></div>";
  }
  return h;
}

function formatHandoffSummary(S, N, doing, recheck, maxShow){
  var m = S.metrics;
  var nextAll = S.readyCandidateIds || [], nextPar = S.readyParallelIds || [];
  var say;
  if(m.landed === m.totalTasks){
    say = "<b>全部 " + m.totalTasks + " 个任务已落地。</b>";
  } else if(nextAll.length){
    var limit = maxShow || 6;
    var pick = nextPar.slice(0, limit);
    var clashNote = nextAll.length > nextPar.length
      ? ("共 " + nextAll.length + " 项就绪，受共享文件互斥最多 <b>" + nextPar.length + "</b> 项同时并发")
      : ("互不依赖且不抢同一批文件");
    say = "已落地 <b>" + m.landed + "/" + m.totalTasks + "</b>　立即可派 <b>" + nextPar.length + "</b> 项（" + clashNote + "）；" +
          "计划窗口 " + N + " 个首推：<em>" + pick.join("　") + (nextPar.length > pick.length ? " 等 " + nextPar.length + " 项" : "") + "</em>";
  } else if(S.mergeBlockers && S.mergeBlockers.length){
    say = "已落地 <b>" + m.landed + "/" + m.totalTasks + "</b>　待确认合并 <b>" + S.mergeBlockers.length + "</b> 项（<em>" +
          S.mergeBlockers.slice(0, 4).map(function(x){ return x.id; }).join("　") +
          (S.mergeBlockers.length > 4 ? " …" : "") + "</em>），确认合并后立即释放冲突文件与下游波次。";
  } else if(doing && doing.length){
    say = "已落地 <b>" + m.landed + "/" + m.totalTasks + "</b>　<b>" + doing.length + "</b> 个任务在途推进（<em>" +
          doing.slice(0, 5).map(function(t){ return t.id; }).join("　") + (doing.length > 5 ? " …" : "") +
          "</em>），完成后自动解锁后续波次。";
  } else if(m.directHardBlocked > 0){
    say = "已落地 <b>" + m.landed + "/" + m.totalTasks + "</b>　当前无立即可派任务：存在 <b>" + m.directHardBlocked + "</b> 项硬阻塞" +
          (m.upstreamBlocked > 0 ? "（牵连 " + m.upstreamBlocked + " 项下游）" : "") + "，详情见窗口预测诊断抽屉。";
  } else {
    say = "已落地 <b>" + m.landed + "/" + m.totalTasks + "</b>　当前没有可派任务：检查前置是否已落地或运行快照是否过期。";
  }
  if(recheck && recheck.length){
    say += "　<b>" + recheck.length + "</b> 个已落地任务待复验：<em>" + recheck.slice(0, 5).map(function(t){ return t.id; }).join("　") +
           (recheck.length > 5 ? " …" : "") + "</em>（不锁下游）。";
  }
  say += wrapupNotice();
  return say;
}

/* ── 统一视域辅助（由 handBody 与 swimBody 共享） ── */
var SWIM_UI = {drawerOpen: false, expandedCards: {}, popoverTask: null};

function taskCheckpointHome(rOrTask){
  if(!rOrTask) return 0;
  if(rOrTask.repair || !Number.isInteger(rOrTask.batchIndex)){
    var sb = Number(rOrTask.sourceBatch);
    if(Number.isFinite(sb) && sb >= 1) return Math.floor(sb) - 1;
    var bi = Number(rOrTask.batchIndex);
    if(Number.isFinite(bi)) return Math.max(0, Math.floor(bi));
    return 0;
  }
  return Math.max(0, rOrTask.batchIndex);
}

function resolveVisibleBatches(S){
  var view = (typeof handoffView === "function") ? handoffView() : {scope: swimScope(), from: null, to: null};
  var totalCps = (S && S.checkpoints) ? S.checkpoints.length : 0;
  var BL = batchLayers(), by = BL.by;
  var bridgeOn = (typeof isBridgeOnline === "function" && isBridgeOnline());
  var repairsByBatch = {}, orphanRepairs = [];
  (DT.tasks || []).forEach(function(t){
    if(!t.repair) return;
    var home = Number(t.sourceBatch) - 1;
    if(Number.isInteger(home) && home >= 0 && home < totalCps){
      (repairsByBatch[home] = repairsByBatch[home] || []).push(t);
    } else {
      orphanRepairs.push(t);
    }
  });

  var stickySet = {};
  (S.checkpoints || []).forEach(function(cp){
    var k = cp.batchIndex, g = by[k] || [], reps = repairsByBatch[k] || [];
    var hasInFlight = g.some(function(t){
      var s = stOf(t.id);
      return s === "doing" || s === "review" || s === "waiting_merge" || s === "recheck";
    }) || reps.some(function(t){ return !isLanded(t.id); });
    var hasMerge = !!(cp.mergeToUnblock && cp.mergeToUnblock.length > 0);
    var hasRun = false;
    if(bridgeOn && typeof taskActiveRun === "function"){
      hasRun = g.concat(reps).some(function(t){
        var rn = taskActiveRun(t.id);
        return !!(rn && rn.phase !== "completed" && rn.phase !== "stopped");
      });
      var bRn = taskActiveRun("batch:" + k);
      if(bRn && bRn.phase !== "stopped"){
        var wInf = typeof bridgeWrapupInfo === "function" ? bridgeWrapupInfo(k) : null;
        var bRecId = bRn.oracle && bRn.oracle.wrapupRecordId;
        var unmergedDone = bRn.phase === "completed" && bRecId && (!wInf || wInf.latestRecordId !== bRecId);
        if(bRn.phase !== "completed" || unmergedDone) hasRun = true;
      }
    }
    var full = batchComplete(k), rec = full ? batchRecord(k) : null;
    var needsWrap = full && (!rec || (rec.verdict !== "clean" && rec.verdict !== "fixed") || batchUncovered(k).length > 0);
    if(hasInFlight || hasMerge || hasRun || needsWrap){
      stickySet[k] = 1;
    }
  });

  var canFold = totalCps > 3 && (DT.tasks || []).length > 6;
  var fromIdx = 0, toIdx = Math.max(0, totalCps - 1);
  if(canFold && view.scope !== "all"){
    if(view.scope === "custom" && Number.isInteger(view.from) && Number.isInteger(view.to)){
      fromIdx = Math.max(0, Math.min(totalCps - 1, view.from));
      toIdx = Math.max(fromIdx, Math.min(totalCps - 1, view.to));
    } else {
      var base = S.activeBatchIndex != null
        ? Math.max(0, Math.min(totalCps - 1, Math.floor(S.activeBatchIndex)))
        : Math.max(0, totalCps - 3);
      fromIdx = base;
      toIdx = Math.min(totalCps - 1, base + 2);
    }
  }
  var visibleSet = {};
  for(var idx = 0; idx < totalCps; idx++){
    if(!canFold || view.scope === "all" || (idx >= fromIdx && idx <= toIdx) || stickySet[idx]){
      visibleSet[idx] = 1;
    }
  }
  return {
    view: view,
    totalCps: totalCps,
    canFold: canFold,
    fromIdx: fromIdx,
    toIdx: toIdx,
    visibleSet: visibleSet,
    stickySet: stickySet,
    repairsByBatch: repairsByBatch,
    orphanRepairs: orphanRepairs
  };
}

function expandViewToInclude(bIdx, bEnd){
  if(!Number.isInteger(bIdx) || bIdx < 0) return false;
  var S = computeSchedule({windowCount: laneCount(), mode: schedMode()});
  var V = resolveVisibleBatches(S);
  if(!V.canFold || V.view.scope === "all") return false;
  var targetEnd = Number.isInteger(bEnd) && bEnd >= bIdx ? bEnd : bIdx;
  if(bIdx >= V.fromIdx && targetEnd <= V.toIdx && V.visibleSet[bIdx]) return false;
  var nf = Math.min(V.fromIdx, bIdx), nt = Math.max(V.toIdx, targetEnd);
  if(nf <= 0 && nt >= V.totalCps - 1){
    if(typeof setHandoffView === "function") setHandoffView("all");
    else if(typeof setSwimScope === "function") setSwimScope("all");
  } else if(typeof setHandoffView === "function"){
    setHandoffView({scope: "custom", from: nf, to: nt});
  }
  return true;
}

function closeSwimPopover(){
  if(SWIM_UI.popoverTask){
    SWIM_UI.popoverTask = null;
    if(typeof BRIDGE !== "undefined" && BRIDGE) BRIDGE.pendingRedraw = false;
    refreshHand();
    return true;
  }
  return false;
}

/* ── 并行窗口调度的渲染 ── */
function nextReadyTaskInLane(S, laneIdx){
  var items = (S.lanes && S.lanes[laneIdx] && S.lanes[laneIdx].items) || [];
  for(var i = 0; i < items.length; i++){
    var info = S.tasksById[items[i].id];
    if(info && info.bridgeAllowed && !info.stackRemind && !(typeof taskActiveRun === "function" && taskActiveRun(info.id))){
      return info;
    }
  }
  return null;
}

function swimSvg(plan, N, scopeOrView){
  var S = plan.schedule || computeSchedule({windowCount: N});
  var V = (scopeOrView && typeof scopeOrView === "object" && scopeOrView.visibleSet)
    ? scopeOrView
    : resolveVisibleBatches(S);
  var scope = (typeof scopeOrView === "string") ? scopeOrView : V.view.scope;
  var useAll = (scope === "all" || !V.canFold);
  var maxBatch = useAll ? Infinity : V.toIdx;

  var visLanes = Array.from({length: N}, function(){ return []; });
  var visMap = {}, hiddenCount = 0, localSpan = 0;
  for(var l = 0; l < N; l++){
    (plan.lanes[l] || []).forEach(function(r){
      var tObj = r.task || taskById(r.id);
      var bHome = tObj && tObj.repair ? taskCheckpointHome(tObj) : taskCheckpointHome(r);
      var inScope = useAll || (typeof scopeOrView === "string" && scopeOrView === "focus" ? bHome <= (S.activeBatchIndex != null ? S.activeBatchIndex + 2 : Infinity) : !!V.visibleSet[bHome]);
      if(r.st === "todo" && !inScope){
        hiddenCount++;
        return;
      }
      visLanes[l].push(r);
      visMap[r.id] = r;
      if(r.end > localSpan) localSpan = r.end;
    });
  }
  if(hiddenCount > 0 && Object.keys(visMap).length === 0){
    hiddenCount = 0; localSpan = plan.span;
    for(var l2 = 0; l2 < N; l2++){
      visLanes[l2] = (plan.lanes[l2] || []).slice();
      visLanes[l2].forEach(function(r){ visMap[r.id] = r; });
    }
  }

  var PAD = 78, TOP = 30, RH = 32, GAP = 9;
  var span = Math.max(localSpan || plan.span, 1);
  var PXD = scope === "all" && span > 30
    ? Math.max(26, Math.min(80, Math.round(960 / span)))
    : Math.max(38, Math.min(120, Math.round(780 / span)));
  var W = Math.round(PAD + span * PXD + 32), H = TOP + N * (RH + GAP) + 16;
  var cpSet = criticalIds();
  var twFn = (typeof textW === "function") ? textW : function(s, px){ return String(s||"").length * (px || 10) * 0.65; };
  var o = [];

  var step = span > 40 ? 5 : (span > 16 ? 2 : 1);
  for(var d = 0; d <= Math.ceil(span); d += step){
    var x = Math.round(PAD + d * PXD);
    o.push('<line class="swgrid" x1="'+x+'" y1="'+(TOP-8)+'" x2="'+x+'" y2="'+(H-12)+'"/>');
    o.push('<text class="swtick" x="'+(x+3)+'" y="'+(TOP-14)+'">'+d+"d</text>");
  }

  /* 标出每个可见检查点最早开工参考线 */
  var cpStarts = {};
  Object.keys(visMap).forEach(function(id){
    var r = visMap[id];
    if(Number.isInteger(r.batchIndex) && r.batchIndex >= 0){
      if(cpStarts[r.batchIndex] == null || r.start < cpStarts[r.batchIndex]) cpStarts[r.batchIndex] = r.start;
    }
  });
  var lastLabelX = -999;
  Object.keys(cpStarts).map(Number).sort(function(a, b){ return a - b; }).forEach(function(k){
    var cx = Math.round(PAD + cpStarts[k] * PXD);
    if(cpStarts[k] > 0) o.push('<line class="swcpline" x1="'+cx+'" y1="'+(TOP-6)+'" x2="'+cx+'" y2="'+(H-12)+'"/>');
    if(cx - lastLabelX >= 46){
      o.push('<text class="swcp" data-act="jumpcp" data-batch="' + k + '" x="'+(cx+3)+'" y="'+(TOP-3)+'"><title>点击定位并展开下方 ' + esc(checkpointId(k)) + '</title>'+esc(checkpointId(k))+"</text>");
      lastLabelX = cx;
    }
  });

  for(var ln = 0; ln < N; ln++){
    var y = TOP + ln * (RH + GAP);
    o.push('<text class="swlane" x="0" y="'+(y+RH/2+4)+'">窗口 '+(ln+1)+"</text>");
    visLanes[ln].forEach(function(r){
      var x0 = Math.round(PAD + r.start * PXD * 10) / 10;
      var w = Math.max(26, Math.round(((r.end - r.start) * PXD - 3) * 10) / 10);
      var crit = !!cpSet[r.id];
      var stCls = (r.st === "doing" || r.st === "review" || r.st === "waiting_merge") ? (" " + r.st) : "";
      var cls = "swbox" + (crit ? " crit" : "") + stCls;
      var tInfo = S.tasksById[r.id];
      var cpTag = Number.isInteger(r.batchIndex) && r.batchIndex >= 0 ? (checkpointId(r.batchIndex) + (tInfo && tInfo.wave ? "·波" + tInfo.wave : "")) : "返工";
      var waitTip = r.waitKind === "clash" && r.waitTarget
        ? ("\n⚡ 与 " + r.waitTarget + " 同改 " + ((r.clashFiles || []).join(", ") || "共享文件") + "，错峰排在其后")
        : (r.waitKind === "stack" && r.stackParent
            ? ("\n🥞 接在开放 PR #" + r.stackPr + " (" + r.stackParent + ") 上起步")
            : (r.waitKind === "dep" && r.waitTarget ? ("\n↳ 等前置 " + r.waitTarget + " 完成") : ""));
      o.push('<g data-node="'+esc(r.id)+'" data-swim-jump="'+esc(r.id)+'">' +
        '<rect class="'+cls+'" x="'+x0+'" y="'+y+'" width="'+w+'" height="'+RH+'" rx="4"><title>' +
          esc("[" + cpTag + " · 窗" + (ln+1) + "] " + r.id + "　" + r.task.title + "\n预计：" + r.start + "d → " + r.end + "d" + waitTip + "\n（点击定位到下方批次任务行）") +
          "</title></rect>" +
        '<text class="swid'+(crit?" crit":"")+'" x="'+(x0+6)+'" y="'+(y+14)+'">'+esc(r.id)+"</text>");
      if(w > 72){
        var tt = r.task.title.replace(/（.*$/, ""), room = w - 12;
        if(twFn(tt, 9.5) > room){
          while(tt.length > 1 && twFn(tt + "…", 9.5) > room) tt = tt.slice(0, -1);
          tt += "…";
        }
        o.push('<text class="swtt" x="'+(x0+6)+'" y="'+(y+26)+'">' + esc(tt) + "</text>");
      }
      o.push("</g>");
      if(r.waitKind === "clash" && r.waitTarget && visMap[r.waitTarget]){
        var from = visMap[r.waitTarget];
        var fy = TOP + from.lane * (RH + GAP) + RH/2;
        o.push('<path class="swgap" d="M'+(PAD+from.end*PXD)+' '+fy+'L'+x0+' '+(y+RH/2)+'"/>');
      }
    });
  }
  return {
    svg: '<svg width="'+W+'" height="'+H+'" viewBox="0 0 '+W+' '+H+'">'+o.join("")+"</svg>",
    hiddenCount: hiddenCount,
    localSpan: Math.round(localSpan * 10) / 10,
    maxBatch: maxBatch
  };
}

function renderCardRowQuickAction(it, S, bridgeOn){
  var id = esc(it.id), st = stOf(it.id), landed = isLanded(it.id);
  if(landed) return "";
  var info = S.tasksById[it.id];
  if(bridgeOn){
    var rn = typeof taskActiveRun === "function" ? taskActiveRun(it.id) : null;
    var active = rn && (rn.phase === "preparing" || rn.phase === "running" || rn.phase === "verifying");
    if(active){
      return '<button type="button" class="cp cact" data-act="swimjump" data-task="' + id + '">⏳ 日志</button>';
    }
    if(info && info.mergeReady){
      return '<button type="button" class="dp rev cact" data-act="b-merge" data-task="' + id + '">🔀 合并</button>';
    }
    if(st === "doing" || st === "review"){
      var revDis = roleButtonAttrs("review", it.id).indexOf(" disabled") === 0;
      if(!revDis) return '<button type="button" class="dp rev cact" data-act="b-dispatch" data-role="review" data-task="' + id + '">▶ 审查</button>';
    }
    if(info && info.bridgeAllowed){
      var ex = info.stackParentPr ? (' data-parent-pr="' + info.stackParentPr + '"') : "";
      return '<button type="button" class="dp cact" data-act="b-dispatch" data-role="impl" data-task="' + id + '"' + ex + '>▶ 派发</button>';
    }
    return "";
  }
  if(st === "doing"){
    return '<button type="button" class="cp cact" data-kind="review" data-task="' + id + '"' + roleButtonAttrs("review", it.id) + '>审查</button>';
  }
  if(st === "todo" && info && info.allowed){
    return '<button type="button" class="cp cact" data-kind="impl" data-task="' + id + '">实施</button>';
  }
  return "";
}

function swimCardsHtml(S, V){
  var bridgeOn = (typeof isBridgeOnline === "function" && isBridgeOnline());
  var vis = V || resolveVisibleBatches(S);
  var useAll = !vis.canFold || vis.view.scope === "all";
  return '<div class="swim-cards">' + S.lanes.map(function(ln, lIdx){
    var filtered = useAll ? ln.items : ln.items.filter(function(it){
      if(it.st !== "todo") return true;
      var tObj = taskById(it.id);
      var bHome = tObj && tObj.repair ? taskCheckpointHome(tObj) : taskCheckpointHome(it);
      return !!vis.visibleSet[bHome];
    });
    var exp = !!SWIM_UI.expandedCards[String(ln.lane)];
    var shown = exp ? filtered : filtered.slice(0, 6);
    var rows = shown.map(function(it){
      var t = taskById(it.id) || {title: it.id};
      var cpLbl = Number.isInteger(it.batchIndex) && it.batchIndex >= 0 ? (checkpointId(it.batchIndex) + "·波" + it.wave) : "返工";
      var clashHint = it.waitKind === "clash" && it.waitTarget ? (" ⚡" + ((it.clashFiles && it.clashFiles[0] && it.clashFiles[0].split("/").pop()) || it.waitTarget)) : "";
      return '<li class="swim-card-row" data-act="swimjump" data-task="' + esc(it.id) + '" title="' + esc(it.id + " " + t.title + " (" + it.start + "d→" + it.end + "d)，点击跳转到下方任务行") + '">' +
        '<span class="ord">' + it.orderInLane + '.</span>' +
        '<span class="cw">' + esc(cpLbl) + '</span>' +
        '<span class="cid' + (it.critical ? ' crit' : '') + '">' + esc(it.id) + (it.critical ? "★" : "") + '</span>' +
        '<span class="ctt">' + esc(t.title + clashHint) + '</span>' +
        '<span class="cdur">' + it.start + '→' + it.end + 'd</span>' +
        renderCardRowQuickAction(it, S, bridgeOn) + '</li>';
    }).join("");
    if(!rows) rows = '<li class="swim-card-row" style="cursor:default;color:var(--muted)">当前视域无分配任务</li>';
    var moreBtn = filtered.length > 6
      ? '<button class="swim-card-more" type="button" data-act="lanecardmore" data-lane="' + ln.lane + '">' +
        (exp ? "收起列表 ▴" : ("展开其余 " + (filtered.length - 6) + " 项 ▾")) + "</button>"
      : "";
    var nextCand = bridgeOn ? nextReadyTaskInLane(S, lIdx) : null;
    var laneDispBtn = bridgeOn && ln.items.length
      ? '<button class="dp" type="button" data-act="b-lanedispatch" data-lane="' + lIdx + '"' +
        (nextCand ? (' title="派发窗口 ' + ln.lane + ' 下一就绪任务 ' + esc(nextCand.id) + '"') : ' disabled title="本窗口当前无立即可派的就绪任务"') +
        '>▶ ' + (nextCand ? esc(nextCand.id) : "派发") + "</button>"
      : "";
    return '<div class="swim-card"><div class="swim-card-hd"><b>窗口 ' + ln.lane + '</b><span>' + filtered.length + (filtered.length < ln.items.length ? "/" + ln.items.length : "") + ' 项 · ' + ln.spanDays + 'd</span>' +
      laneDispBtn +
      (ln.items.length ? '<button class="cp" type="button" data-act="lanecopy" data-lane="' + (ln.lane - 1) + '">复制序列 ⧉</button>' : '') +
      '</div><ul class="swim-card-list">' + rows + '</ul>' + moreBtn + '</div>';
  }).join("") + '</div>';
}

function renderSwimAutopilotHead(S, V){
  var bridgeOn = (typeof isBridgeOnline === "function" && isBridgeOnline());
  var wrappedCps = S.checkpoints.filter(function(cp){
    var r = batchRecord(cp.batchIndex);
    return batchComplete(cp.batchIndex) && r && (r.verdict === "clean" || r.verdict === "fixed");
  }).length;
  if(!bridgeOn){
    return '<div class="swim-auto-head off">' +
      '<span>离线排程视图 · 启动在线交接台即可在此直接启停 Auto-Pilot、单任务派发与自动批次收口</span>' +
      '<div class="sa-budget"><span>收口进度 ' + wrappedCps + '/' + S.checkpoints.length + ' 批</span>' +
      '<button class="cp" type="button" data-kind="kick">复制开工总提示词</button></div></div>';
  }
  var cfg = BRIDGE.config || {}, ap = BRIDGE.autopilot || {};
  var curPreset = cfg.preset || "semi_merge";
  var presetDefs = [
    ["manual", "预设: 手动单任务"],
    ["semi_merge", "预设: 半自动·停在合并 (默认)"],
    ["semi_wrapup", "预设: 半自动·停在收口"],
    ["auto_batch", "预设: 全自动·单批"],
    ["auto_pipeline", "预设: 全自动·流水线"]
  ];
  var presetOpts = presetDefs.map(function(pair){
    return '<option value="' + pair[0] + '"' + (curPreset === pair[0] ? " selected" : "") + ">" + esc(pair[1]) + "</option>";
  }).join("");
  var defImpl = effectiveRoute("__default__", "impl");
  var autoDis = !defImpl || !defImpl.ready;
  var mainBtn = ap.active
    ? '<button class="dp warn" type="button" data-act="b-autopause">⏸ 暂停推进</button>'
    : '<button class="dp" type="button" data-act="b-autostart"' + (autoDis ? " disabled" : "") + ' title="按当前预设在窗口区一键启动无冲突自动推进">▶ 自动推进</button>';
  var pillHtml = "";
  if(ap.takeoverCard){
    pillHtml = '<button type="button" class="btag" style="color:var(--fail);border-color:#E8C4BD;cursor:pointer" data-act="jumpcp" data-batch="' + Number(ap.takeoverCard.batchIndex || 0) + '">🛑 ' + esc(ap.takeoverCard.checkpointId + " · " + ap.takeoverCard.step) + "</button>";
  } else if(S.mergeBlockers.length){
    pillHtml = '<button type="button" class="btag wait-pill" style="cursor:pointer" data-act="swimjump" data-task="' + esc(S.mergeBlockers[0].id) + '">⏳ 等待确认合并 ' + esc(S.mergeBlockers[0].id) + "</button>";
  } else if(ap.active && ap.waitingReason){
    pillHtml = '<span class="btag wait-pill">⏳ ' + esc(ap.waitingReason) + "</span>";
  } else if(!ap.active && ap.pausedReason){
    pillHtml = '<span class="btag" style="color:var(--warn);border-color:#E5D3A6" title="' + esc(ap.pausedReason) + '">' + esc(ap.pausedReason) + "</span>";
  }
  return '<div class="swim-auto-head">' +
    '<select data-bfield="preset"' + (ap.active ? ' disabled title="自动推进运行期间已锁定推进预设，请先暂停推进后再切换"' : ' title="五档自动化推进预设（与下方控制台实时同步）"') + ">" + presetOpts + "</select>" +
    mainBtn +
    '<button class="cp" type="button" data-act="b-guardrail-open" title="查看并配置 4 项自动推进安全护栏上限">🛡 护栏</button>' +
    pillHtml +
    '<div class="sa-budget">' +
      '<span>已派 <b>' + (ap.dispatchedCount || 0) + (ap.maxDispatches ? "/" + ap.maxDispatches : "") + '</b></span>' +
      '<span>· 收口 <b>' + wrappedCps + '/' + S.checkpoints.length + '</b> 批</span>' +
    '</div></div>';
}

function renderSwimCheckpointBar(S, V){
  if(!S.checkpoints.length) return "";
  var bridgeOn = (typeof isBridgeOnline === "function" && isBridgeOnline());
  var chips = S.checkpoints.filter(function(cp){ return !!V.visibleSet[cp.batchIndex]; }).map(function(cp){
    var k = cp.batchIndex;
    var full = batchComplete(k), rec = full ? batchRecord(k) : null;
    var notLanded = (batchLayers().by[k] || []).filter(function(t){ return !isLanded(t.id); }).map(function(t){ return t.id; });
    var cpReps = V.repairsByBatch[k] || [];
    var pendReps = cpReps.filter(function(t){ return !isLanded(t.id); });
    var isStickyOut = V.canFold && V.view.scope !== "all" && (k < V.fromIdx || k > V.toIdx);
    var prog = cp.landedCount + "/" + cp.totalTasks + (cp.waveCount > 1 ? (" · 波" + cp.waveCount) : "");
    var btns = "";
    if(bridgeOn){
      var wRun = taskActiveRun("batch:" + k);
      var wRunning = wRun && (wRun.phase === "preparing" || wRun.phase === "running" || wRun.phase === "verifying");
      var wInfo = bridgeWrapupInfo(k);
      var wRecId = (wRun && wRun.oracle && wRun.oracle.wrapupRecordId) || "";
      var unmergedWrap = wRun && wRun.phase === "completed" && wRun.oracle && wRun.oracle.verified && wRecId && (!wInfo || wInfo.latestRecordId !== wRecId);
      if(!full || pendReps.length){
        btns += '<button type="button" class="mini pri" data-act="b-autobatch" data-batch="' + k + '" title="仅针对 ' + esc(cp.id) + ' 启动自动推进围栏">▶ 本批</button>';
      }
      if(wRunning){
        btns += '<button type="button" class="mini" data-act="jumpcp" data-batch="' + k + '" title="正在独立工作树收口，点击定位查看实时日志">⏳ 收口中</button>';
      } else if(unmergedWrap){
        btns += '<button type="button" class="mini rev" data-act="b-mergewrapup" data-batch="' + k + '" data-record="' + esc(wRecId) + '">🔀 合并记录</button>';
      } else if(!full){
        btns += '<button type="button" class="mini" disabled title="未落齐（差 ' + esc(notLanded.slice(0, 10).join("、")) + '）">收口·差' + notLanded.length + "</button>";
      } else if(pendReps.length){
        btns += '<button type="button" class="mini" data-act="jumpcp" data-batch="' + k + '" title="open 返工在途：' + esc(pendReps.map(function(x){return x.id;}).join("、")) + '">open·返工' + pendReps.length + "</button>";
      } else if(rec && (rec.verdict === "clean" || rec.verdict === "fixed") && batchUncovered(k).length === 0){
        btns += '<button type="button" class="mini" data-act="b-dispatch" data-role="batch" data-task="batch:' + k + '" title="已完成收口 (' + esc(rec.verdict) + ')，点击可重新收口">✓ 已收口</button>';
      } else {
        var rBatch = effectiveRoute("batch:" + k, "batch");
        var bDis = rBatch && !rBatch.ready;
        btns += '<button type="button" class="mini rev" data-act="b-dispatch" data-role="batch" data-task="batch:' + k + '"' + (bDis ? " disabled" : "") + ' title="一键建立独立收口工作树并派发收口">' + (rec && rec.verdict === "open" ? "▶ 复收口" : "▶ 收口") + "</button>";
      }
    } else if(full){
      btns += '<button type="button" class="mini cp" data-kind="batch" data-batch="' + k + '">复制收口</button>';
    }
    return '<div class="swim-cp-chip' + (isStickyOut ? " sticky" : "") + '" data-cp-chip="' + k + '">' +
      '<button type="button" class="cp-nm" data-act="jumpcp" data-batch="' + k + '" title="定位并展开下方 ' + esc(cp.id) + '">' + esc(cp.id) + "</button>" +
      '<span class="cp-pg">' + esc(prog) + "</span>" +
      btns + "</div>";
  }).join("");
  return chips ? ('<div class="swim-cp-bar">' + chips + "</div>") : "";
}

function renderSwimTaskPopover(S){
  var tid = SWIM_UI.popoverTask;
  if(!tid) return "";
  var t = taskById(tid);
  if(!t) return "";
  var bridgeOn = (typeof isBridgeOnline === "function" && isBridgeOnline());
  var st = stOf(tid), landed = isLanded(tid);
  var info = S.tasksById[tid] || null;
  var adm = landed ? {allowed: false, reasons: []} : admission(tid);
  var cpHome = taskCheckpointHome(t.repair ? t : (info || {batchIndex: batchLayers().lv[tid] || 0}));
  var metaTag = (t.repair ? ("返工·第" + t.sourceBatch + "批") : checkpointId(cpHome)) +
    (info && info.wave ? (" · 波" + info.wave) : "") +
    (info && info.lane ? (" · 窗" + info.lane) : "");
  var acts = "";
  if(bridgeOn){
    acts += renderTaskRoutePill(tid, st, landed);
    if(info && info.mergeReady && !landed){
      acts += '<button class="dp rev" type="button" data-act="b-merge" data-task="' + esc(tid) + '">🔀 确认合并</button>';
    }
    acts += renderTaskDispatchBtns(tid, st, adm, landed, info);
    var run = taskActiveRun(tid);
    if(run){
      var rRunning = (run.phase === "preparing" || run.phase === "running" || run.phase === "verifying");
      acts += '<button class="cp" type="button" data-act="b-takeover" data-run="' + esc(run.runId) + '">🖥 接管</button>';
      if(rRunning) acts += '<button class="cp err" type="button" data-act="b-stop" data-run="' + esc(run.runId) + '">⏹ 停止</button>';
    }
  }
  acts += '<button class="cp" type="button" data-kind="impl" data-task="' + esc(tid) + '"' + (!adm.allowed ? " disabled" : "") + ">" + (bridgeOn ? "复制实施" : "实施") + "</button>";
  acts += '<button class="cp" type="button" data-kind="review" data-task="' + esc(tid) + '"' + roleButtonAttrs("review", tid) + ">" + (bridgeOn ? "复制审查" : "审查") + "</button>";
  acts += '<button class="cp" type="button" data-act="swimjump" data-task="' + esc(tid) + '">↓ 跳到任务行</button>';
  return '<div class="swim-popover" data-popover-task="' + esc(tid) + '">' +
    '<div class="swim-popover-hd">' +
      "<b>" + esc(tid) + "</b>" +
      "<span>" + esc(t.title) + "</span>" +
      '<span class="btag">' + esc(metaTag + " · " + ST_TEXT[st]) + "</span>" +
      '<button type="button" class="close-pop" data-act="swimpopclose" title="关闭操作浮层 (Esc)">✕</button>' +
    "</div>" +
    '<div class="swim-popover-acts">' + acts + "</div></div>";
}

function swimBody(){
  var N = laneCount(), mode = schedMode(), view = swimView(), scope = swimScope();
  var plan = planLanes(N, {mode: mode}), S = plan.schedule, m = S.metrics, ew = effectiveParallelWidth(plan);
  var bridgeOn = (typeof isBridgeOnline === "function" && isBridgeOnline());
  var unlandedTotal = Math.max(0, m.totalTasks - m.landed);
  var buttons = "";
  for(var i = 1; i <= 6; i++){
    buttons += '<button class="nb' + (i === N ? " on" : "") + '" type="button" data-act="lanes" data-n="' + i + '">' + i + "</button>";
  }
  var totalBlocked = m.directHardBlocked + m.upstreamBlocked;
  var speedup = (m.spanDays > 0 && m.serialDays > m.spanDays) ? (Math.round((m.serialDays / m.spanDays) * 10) / 10) : null;
  var anyPrep = !bridgeOn && RT.status !== "stale" && (DT.tasks || []).some(function(t){ return S.tasksById[t.id] && S.tasksById[t.id].prepNeeded; });

  var V = resolveVisibleBatches(S);
  var canFocus = V.canFold;
  var customSeg = V.view.scope === "custom"
    ? '<button type="button" class="on" data-act="swimscope" data-scope="focus" title="点击收回到默认近 3 批聚焦视域">视域(' + esc(checkpointId(V.fromIdx) + ".." + checkpointId(V.toIdx)) + ')</button>'
    : "";
  var scopeSeg = canFocus
    ? '<div class="swim-seg" title="上方窗口预测与下方批次列表共享同一视域（含粘性在途/待收口批次）">' +
      '<button type="button" class="' + (V.view.scope === "focus" ? "on" : "") + '" data-act="swimscope" data-scope="focus">聚焦近3批</button>' +
      customSeg +
      '<button type="button" class="' + (V.view.scope === "all" ? "on" : "") + '" data-act="swimscope" data-scope="all">展开全部批次(' + S.checkpoints.length + ')</button></div>'
    : "";

  var h = '<div class="swim">' +
    renderSwimAutopilotHead(S, V) +
    '<div class="swimtop">' +
      '<span class="txt">候选任务 <b>' + m.readyNowParallel + '</b>' +
        (m.readyNowTotal > m.readyNowParallel ? " <small>(共 " + m.readyNowTotal + " 项就绪)</small>" : "") +
        ' · 计划窗口 <b>' + N + '</b> · 可预测任务 <b>' + m.placed + '/' + unlandedTotal + '</b> · 预测跨度 <b>' + m.spanDays + '</b> 人天' +
        (ew.tight ? ' · 实际峰值并发 <b>' + ew.width + '</b>' : '') +
      '</span>' +
      '<div class="swim-ctrls">' +
        '<div class="swim-seg" title="检查点优先：紧凑完成早期检查点以便及时收口；跨批滚动：追求全局关键路径极限吞吐">' +
          '<button type="button" class="' + (mode === "checkpoint_first" ? "on" : "") + '" data-act="schedmode" data-mode="checkpoint_first">检查点优先</button>' +
          '<button type="button" class="' + (mode === "rolling" ? "on" : "") + '" data-act="schedmode" data-mode="rolling">跨批滚动</button>' +
        '</div>' +
        scopeSeg +
        '<div class="swim-seg" title="切换甘特时间轴或按窗口分列的任务卡片">' +
          '<button type="button" class="' + (view === "timeline" ? "on" : "") + '" data-act="swimview" data-view="timeline">时间轴</button>' +
          '<button type="button" class="' + (view === "cards" ? "on" : "") + '" data-act="swimview" data-view="cards">窗口卡片</button>' +
        '</div>' +
        '<span class="swimn">窗口数 ' + buttons + '</span>' +
      '</div>' +
    '</div>' +
    '<div class="swim-kpis">' +
      '<div class="swim-kpi"><span class="kl">立即可并发派发</span><span class="kv">' + m.readyNowParallel + '<small>/ ' + unlandedTotal + ' 待办</small></span>' +
        '<span class="ks' + (m.readyNowParallel > 0 ? ' ok' : '') + '">' + (m.readyNowTotal > m.readyNowParallel ? ('共 ' + m.readyNowTotal + ' 项就绪（已去同文件冲突）') : (m.readyNowParallel > 0 ? '无文件写冲突，可同时开跑' : '等待前置或硬阻塞解除')) + '</span></div>' +
      '<div class="swim-kpi"><span class="kl">已排入预测计划</span><span class="kv">' + m.placed + '<small>/ ' + unlandedTotal + ' 项</small></span>' +
        '<span class="ks' + (totalBlocked === 0 ? ' ok' : ' warn') + '">' + (totalBlocked === 0 ? '0 硬阻塞，全量任务已入列' : ('硬阻塞 ' + m.directHardBlocked + ' 项 · 牵连 ' + m.upstreamBlocked + ' 项')) + '</span></div>' +
      '<div class="swim-kpi"><span class="kl">预测剩余跨度</span><span class="kv">' + m.spanDays + '<small>人天</small></span>' +
        '<span class="ks">' + (speedup ? ('串行 ' + m.serialDays + 'd · 并行提速 ' + speedup + '×') : ('串行合计 ' + m.serialDays + ' 人天')) + '</span></div>' +
      '<div class="swim-kpi"><span class="kl">实际并发利用率</span><span class="kv">峰值 ' + m.peakConcurrency + '<small>· 均 ' + m.avgConcurrency + '</small></span>' +
        '<span class="ks' + (ew.tight ? ' warn' : '') + '">' + (ew.tight ? ('受依赖/共享文件限制，超 ' + m.peakConcurrency + ' 窗不再提速') : ('匹配 ' + N + ' 窗口并发容量')) + '</span></div>' +
    '</div>';

  if(anyPrep){
    h += '<div class="swim-strip"><span>💡 排程已按「派发时自动准备 worktree」做前瞻预测；启动在线交接台可一键建树派发，离线手工复制「实施」仍须先执行 <code>prepare-task</code>。</span></div>';
  }
  if(S.mergeBlockers.length){
    h += '<div class="swim-strip merge"><b>🔀 待确认合并解锁：</b>' +
      S.mergeBlockers.slice(0, 5).map(function(mb){
        return '<button type="button" class="sp-pill merge" data-act="swimjump" data-task="' + esc(mb.id) + '" title="点击展开并定位到 ' + esc(mb.id) + ' 任务行确认合并">' + esc(mb.id) + (mb.unblockCount ? " → 解锁 " + mb.unblockCount + " 项" : "") + "</button>";
      }).join("") +
      (S.mergeBlockers.length > 5 ? '<span>等 ' + S.mergeBlockers.length + ' 项</span>' : '') + '</div>';
  }
  if(plan.active.length){
    h += '<div class="swim-strip"><b>执行中 (' + plan.active.length + ')：</b>' +
      plan.active.slice(0, 8).map(function(t){
        var st = stOf(t.id);
        return '<span class="sp-pill ' + st + '">' + esc(t.id) + ' · ' + ST_TEXT[st] + '</span>';
      }).join("") +
      (plan.active.length > 8 ? '<span>等 ' + plan.active.length + ' 项</span>' : '') + '</div>';
  }

  /* 结构化折叠硬阻塞诊断抽屉：彻底告别分号拼接纯文本墙 */
  if(S.blockedGroups.length){
    var badges = S.blockedGroups.map(function(grp){
      return '<span class="bdg">' + esc(grp.label) + " · <b>" + grp.count + "</b></span>";
    }).join("");
    h += '<div class="swim-drawer">' +
      '<button class="swim-drawer-hd" type="button" data-act="swimblocktoggle">' +
        '<b>⚠ ' + totalBlocked + ' 项任务未排入时间轴</b>' + badges +
        '<span class="tog">' + (SWIM_UI.drawerOpen ? "收起诊断 ▴" : "展开分组诊断 ▾") + '</span>' +
      '</button>';
    if(SWIM_UI.drawerOpen){
      h += '<div class="swim-drawer-bd">' + S.blockedGroups.map(function(grp){
        var shownT = grp.tasks.slice(0, 16).map(function(it){
          return '<span class="swim-bitem" title="' + esc(it.title + " — " + it.detail) + '">' +
            '<button class="chip" data-id="' + esc(it.id) + '">' + esc(it.id) + '</button>' +
            (it.downstreamCount > 0 ? '<small>影响' + it.downstreamCount + '</small>' : '') + '</span>';
        }).join("");
        if(grp.tasks.length > 16){
          shownT += '<span class="swim-bitem">…其余 ' + (grp.tasks.length - 16) + ' 项</span>';
        }
        return '<div class="swim-bgrp"><h6><b>' + esc(grp.label) + '</b><span>' + esc(grp.code) + ' · ' + grp.count + ' 项</span></h6>' +
          '<div class="swim-blist">' + shownT + '</div></div>';
      }).join("") + '</div>';
    }
    h += '</div>';
  }

  h += renderSwimCheckpointBar(S, V);

  if(view === "cards"){
    h += swimCardsHtml(S, V);
  } else {
    var svgOut = swimSvg(plan, N, V);
    h += '<div class="swimbox">' + svgOut.svg + '</div>';
    h += renderSwimTaskPopover(S);
    if(svgOut.hiddenCount > 0 || (V.canFold && V.view.scope !== "all")){
      var toggleScope = V.view.scope === "all" ? "focus" : "all";
      var toggleLbl = V.view.scope === "all" ? "收回聚焦视域" : "展开全部批次 →";
      h += '<div class="swim-focus-bar"><span>当前统一视域 <b>' + esc(checkpointId(V.fromIdx)) + ' ~ ' +
        esc(checkpointId(Math.min(S.checkpoints.length - 1, V.toIdx))) + '</b>（局部跨度 ' + svgOut.localSpan +
        'd / 全项目 ' + m.spanDays + 'd' + (svgOut.hiddenCount > 0 ? ('，已折叠视域外 ' + svgOut.hiddenCount + ' 项待办') : '') + '）</span>' +
        '<button class="cp" type="button" data-act="swimscope" data-scope="' + toggleScope + '">' + toggleLbl + '</button></div>';
    }
    var hasAnyLane = plan.lanes.some(function(rs){ return rs.length > 0; });
    if(hasAnyLane){
      h += '<div class="swimcp">';
      plan.lanes.forEach(function(rs, l){
        if(!rs.length) return;
        var previewIds = rs.slice(0, 7).map(function(r){ return r.id; }).join(" → ") + (rs.length > 7 ? (" → …（共 " + rs.length + " 项 · " + rs[rs.length - 1].end + "d）") : ("（" + rs.length + " 项 · " + rs[rs.length - 1].end + "d）"));
        var nextCandL = bridgeOn ? nextReadyTaskInLane(S, l) : null;
        var laneLeadBtn = bridgeOn
          ? '<button class="dp" type="button" data-act="b-lanedispatch" data-lane="' + l + '"' +
            (nextCandL ? (' title="一键派发窗口 ' + (l+1) + ' 下一就绪任务 ' + esc(nextCandL.id) + '"') : ' disabled title="窗口 ' + (l+1) + ' 当前无立即可派的就绪任务"') +
            '>▶ ' + (nextCandL ? esc(nextCandL.id) : "派发") + '</button>'
          : "";
        h += '<div class="swim-lane-row">' + laneLeadBtn +
          '<button type="button" style="flex:1" data-act="lanecopy" data-lane="' + l + '"><span class="w">窗口 ' + (l+1) + '</span><span class="s">' + esc(previewIds) + '</span><span class="w">复制序列 ⧉</span></button></div>';
      });
      h += '</div>';
    }
  }
  return h + '</div>';
}

function laneSeqText(l){
  var N = laneCount(), plan = planLanes(N, {mode: schedMode()}), rs = plan.lanes[l] || [];
  var L = ['# ' + D.project + ' 窗口 ' + (l+1) + ' 预测序列（模式：' + (schedMode() === 'rolling' ? '跨批滚动' : '检查点优先') + '）',
           '每项开始前重新核验当前绑定、契约、前置落地、路径冲突和批次收口。'];
  L.push('工作树候选位置：' + hTree(l+1) + '。先核仓库、分支和任务/窗口拥有者；已存在目录仅在绑定一致时复用。登记窗口ID与实际工作树，整个序列结束后核MERGED和零开放依赖再清理。');
  rs.forEach(function(r, i){
    var tInfo = plan.schedule && plan.schedule.tasksById[r.id];
    var cpWave = tInfo ? ('[' + checkpointId(tInfo.batchIndex) + '·波' + tInfo.wave + '] ') : '';
    L.push((i+1) + '. ' + cpWave + r.id + ' ' + r.task.title + '；预测 ' + r.start + ' → ' + r.end + ' 人天；当前准入 ' + JSON.stringify(admission(r.id).reasons.map(function(x){return x.code;})));
  });
  return L.join('\n');
}


C.schedule = function(){
  if(!(DT.tasks||[]).length) return "";
  var tip = TP && Object.keys(TP).length
    ? "抢同一批文件的任务自动错峰并拆入不同波次，虚线标出冲突前序任务"
    : "补上 handoff.taskPaths，排程才能连「两个任务抢同一个文件」一起躲开";
  return '<div id="swimbox">' + swimBody() + "</div>" +
    '<div class="legend"><span>一条窗口即一个并发工作树槽位，与在线并发度双向同步</span>' +
    "<span><i class=\"crit\"></i>关键路径上的任务</span>" +
    "<span>" + tip + "</span>" +
    "<span>点时间轴或窗口卡片中的任务可直接展开并定位到下方批次行</span></div>";
};


/* 交接台在概览页只留一张入口卡。真正的整页在侧边栏里（见 renderHandoff）。
   保留这个组件是为了向后兼容：存量 presentation.json 里的 {"type":"handoff"}
   不用改就仍然有效，note 照旧显示，只是不再占概览页一大片 */
C.handoff = function(){
  if(!(DT.tasks||[]).length) return "";
  var tasks = DT.tasks, N = laneCount(), S = computeSchedule({windowCount: N, mode: schedMode()});
  var recheck = tasks.filter(function(t){ return stOf(t.id) === "recheck"; });
  var say = formatHandoffSummary(S, N, S.activeTasks, recheck, 6);
  return '<div class="hentry" id="hentry"><span class="bar"><i style="width:' +
    (tasks.length ? Math.round(100 * S.metrics.landed / tasks.length) : 0) + '%"></i></span>' +
    '<span class="txt">' + say + "</span>" +
    '<button class="cp big" data-act="gohand">打开任务交接台 →</button></div>';
};

/* 交接台整页：侧边栏点进来的那一页。顺序是先看怎么分窗口，再拿提示词派活 */
function renderHandoff(){
  var tasks = DT.tasks || [];
  var h = '<div class="eyebrow"><span class="num">⚡</span><span>派活</span></div>' +
          '<div class="doc hpage"><h1>任务交接台</h1>';
  if(!tasks.length){
    h += '<p class="hhint">19 节没抽到任务表，交接台没东西可派。' +
         "检查那一节的表格列序是不是 8 列：ID | 标题 | 模块 | 依赖 | 输入 | 产出 | 验收标准 | 预估。</p></div>";
    return h;
  }
  h += '<p class="hhint">每个任务按钮按角色分化上下文：实施带任务事实、邻域、代码依赖及样式卡/基座；' +
       "审查先按验收、边界、下游期望与台账约束列预期再对照 diff 与实施笔记；" +
       "查 bug 聚焦供需接缝、入口与近期改动。提示词第 1 步按小节折叠读取所引正文；" +
       "交接台支持键盘 ↑/↓（或 j/k）选任务、回车复制主可派按钮。</p>";

  var sw = C.schedule();
  if(sw){
    h += '<section class="blk"><h2>窗口预测计划<span class="k">LANES</span></h2>' +
      '<p class="note">离线查看预测分配，在线与最大并发度双向同步。排程受两条约束：' +
      "依赖层级管「谁必须等谁」，taskPaths 管「谁和谁会改同一个文件」——" +
      "后者依赖图完全看不见，只有排在这里才躲得开。</p>" + sw + "</section>";
  }
  h += '<section class="blk"><h2>按批次派活<span class="k">HANDOFF</span></h2>' +
    '<p class="note">批次按依赖层级自动算出，同一批内互不依赖。' +
    "状态四格：待派 → 进行中 → 审查中 → 已落地。「实施」「审查」复制成功会自动推前两格；" +
    "落地状态由refresh-runtime核验GitHub MERGED后投影，复制只记录执行意图。" +
    "每推一格，上面的窗口调度和下面的可派集合一起重算。</p>" +
    C.handbatch() + "</section></div>";
  return h;
}

C.handbatch = function(){
  if(!(DT.tasks||[]).length) return "";
  var tip = TP && Object.keys(TP).length
    ? "标了 ✕ 的两个任务会改到同一批文件，别同时派"
    : "想让它连文件冲突也一起防，在 presentation.json 里补 handoff.taskPaths";
  return '<div class="hand" id="handbox">' + handBody() + "</div>" +
    '<div class="legend"><span>批次按依赖层级自动算出，同一批内互不依赖</span>' +
    "<span>状态：待派 → 进行中 → 审查中 → 已落地；「实施」「审查」自动推前两格，「已落地」由GitHub MERGED核验产生</span>" +
    "<span>批次收口：一批全部落地后可点；未收口默认只提醒，收口为open且有未落地的S1返工时锁下一批（wrapupGate设为strict则未收口即锁）；复制不改状态</span>" +
    "<span>" + tip + "</span>" +
    "<span>其他检出同步后运行refresh-runtime；所有视图读取同一核验快照</span></div>";
};

/* 状态一变，能并发派的集合和窗口排程都跟着变，整块重画最省事也最不容易出错。
   重画后要补 chipify，否则「等 M1-T3」里的编号会从可点芯片退化成纯文本 */
var RUN_LOG_BOTTOM_THRESHOLD = 24;

function isRunLogAtBottom(el){
  if(!el) return true;
  var sh = Number(el.scrollHeight) || 0;
  var st = Number(el.scrollTop) || 0;
  var ch = Number(el.clientHeight) || 0;
  return (sh - st - ch) <= RUN_LOG_BOTTOM_THRESHOLD;
}

function captureOpenLogScrolls(){
  if(typeof document === "undefined" || typeof BRIDGE === "undefined" || !BRIDGE || !BRIDGE.openLogs) return;
  Object.keys(BRIDGE.openLogs).forEach(function(runId){
    var st = BRIDGE.openLogs[runId];
    if(!st || !st.open) return;
    var el = document.getElementById && document.getElementById("rlog-" + runId);
    if(el){
      st.pinnedBottom = isRunLogAtBottom(el);
      st.scrollTop = Number(el.scrollTop) || 0;
    }
  });
}

function restoreOpenLogScrolls(){
  if(typeof document === "undefined" || typeof BRIDGE === "undefined" || !BRIDGE || !BRIDGE.openLogs) return;
  Object.keys(BRIDGE.openLogs).forEach(function(runId){
    var st = BRIDGE.openLogs[runId];
    if(!st || !st.open) return;
    var el = document.getElementById && document.getElementById("rlog-" + runId);
    if(!el) return;
    if(st.pinnedBottom === false){
      el.scrollTop = Math.max(0, Number(st.scrollTop) || 0);
    } else {
      el.scrollTop = Number(el.scrollHeight) || 0;
      st.scrollTop = Number(el.scrollTop) || 0;
      st.pinnedBottom = true;
    }
  });
}

function refreshHand(){
  if(typeof document !== "undefined"){
    captureOpenLogScrolls();
    var box = document.getElementById("handbox");
    if(box && typeof handBody === "function"){
      box.innerHTML = handBody();
      if(typeof chipify === "function") chipify(box);
      restoreOpenLogScrolls();
    }
    var sw = document.getElementById("swimbox");
    if(sw && typeof swimBody === "function"){ sw.innerHTML = swimBody(); }
    var he = document.getElementById("hentry");
    if(he && typeof C !== "undefined" && typeof C.handoff === "function"){
      var wrap = he.parentNode, tmp = document.createElement("div");
      tmp.innerHTML = C.handoff();
      if(tmp.firstChild) wrap.replaceChild(tmp.firstChild, he);
    }
  }
  if(typeof navBadge === "function") navBadge();
}

var kbFocusId = null;
function handKeyDown(e){
  if(typeof BRIDGE !== "undefined" && BRIDGE && BRIDGE.guardrailModal) return false;
  if(typeof document !== "undefined" && document.activeElement && document.activeElement.tagName){
    var fTag = String(document.activeElement.tagName).toUpperCase();
    if(fTag === "INPUT" || fTag === "SELECT" || fTag === "TEXTAREA" || fTag === "BUTTON") return false;
  }
  if(e.key === "Enter" && SWIM_UI.popoverTask && !e.ctrlKey && !e.metaKey && !e.altKey && typeof document !== "undefined"){
    var swEl = document.getElementById("swimbox");
    var popEl = swEl && swEl.querySelector && swEl.querySelector(".swim-popover");
    if(popEl){
      var pBtn = popEl.querySelector('.dp:not([disabled]):not([data-act="b-merge"]):not([data-act="b-mergewrapup"]), .cp[data-kind="impl"]:not([disabled]), .cp[data-kind="review"]:not([disabled])');
      if(pBtn && pBtn.dataset && pBtn.dataset.act !== "b-merge" && pBtn.dataset.act !== "b-mergewrapup"){
        e.preventDefault(); pBtn.click(); return true;
      }
    }
    return false;
  }
  var box = document.getElementById("handbox");
  if(!box || e.ctrlKey || e.metaKey || e.altKey) return false;
  var rows = Array.prototype.slice.call(box.querySelectorAll(".hbody:not([hidden]) .htask"));
  if(!rows.length) return false;
  var step = (e.key === "ArrowDown" || e.key === "j") ? 1 : (e.key === "ArrowUp" || e.key === "k") ? -1 : 0;
  if(step){
    e.preventDefault();
    var idx = rows.findIndex(function(r){ return r.dataset.t === kbFocusId; });
    idx = idx < 0 ? (step > 0 ? 0 : rows.length - 1) : (idx + step + rows.length) % rows.length;
    rows.forEach(function(r){ r.classList.remove("kb-focus"); });
    rows[idx].classList.add("kb-focus");
    kbFocusId = rows[idx].dataset.t;
    if(rows[idx].scrollIntoView) rows[idx].scrollIntoView({block: "nearest"});
    return true;
  }
  if(e.key === "Enter" && kbFocusId){
    var cur = rows.find(function(r){ return r.dataset.t === kbFocusId; });
    if(cur){
      var btn = cur.querySelector('.dp:not([disabled]):not([data-act="b-merge"]):not([data-act="b-mergewrapup"]), .cp[data-kind="impl"]:not([disabled]), .cp[data-kind="review"]:not([disabled]), .cp[data-kind="resume"]:not([disabled])');
      if(btn && (!btn.dataset || (btn.dataset.act !== "b-merge" && btn.dataset.act !== "b-mergewrapup"))){
        e.preventDefault(); btn.click(); return true;
      }
    }
  }
  return false;
}

/* ── v3.5.0 本机 Rust 派发底座连接、两级显式选模、检查点闭环与实时日志/接管 ── */
var BRIDGE = {
  connected: false,
  csrf: null,
  config: null,
  discovery: null,
  runs: [],
  autopilot: null,
  snapshot: null,
  openLogs: {},
  editTask: null,
  editRole: null,
  editDraft: null,
  bcRootDraft: null,
  focusOutTimer: null,
  pendingRedraw: false,
  toast: null,
  toastOk: false,
  refreshingModels: false,
  es: null,
  logTimer: null,
  protoTimer: null,
  protoHint: false,
  closing: false,
  shutdown: false,
  roomOpen: false,
  roomStage: "S2",
  roomDraft: null,
  roomLatest: null,
  roomSelections: {},
  roomSavePref: false,
  roomBusy: false,
  guardrailModal: null
};

function isFullAutoPreset(p){
  return p === "auto_batch" || p === "auto_pipeline";
}

function clampGuardrailInt(val, minV, maxV, defV){
  var n = Math.round(Number(val));
  if(!Number.isFinite(n)) return defV;
  return Math.max(minV, Math.min(maxV, n));
}

function currentGuardrailValues(){
  var cfg = (BRIDGE && BRIDGE.config) || {};
  var rawImplMin = cfg.implTimeoutSec != null ? Math.round(Number(cfg.implTimeoutSec) / 60) : 90;
  var rawRevMin = cfg.reviewTimeoutSec != null ? Math.round(Number(cfg.reviewTimeoutSec) / 60) : 40;
  return {
    maxAutoCheckpoints: clampGuardrailInt(cfg.maxAutoCheckpoints, 1, 50, 3),
    maxWrapupRounds: clampGuardrailInt(cfg.maxWrapupRounds, 1, 5, 2),
    maxRepairsPerRound: clampGuardrailInt(cfg.maxRepairsPerRound, 1, 20, 6),
    maxWallHours: clampGuardrailInt(cfg.maxWallHours, 1, 72, 6),
    implTimeoutMin: clampGuardrailInt(rawImplMin, 5, 360, 90),
    reviewTimeoutMin: clampGuardrailInt(rawRevMin, 5, 240, 40)
  };
}

function openGuardrailModal(mode, opts){
  var base = currentGuardrailValues();
  var o = opts || {};
  BRIDGE.guardrailModal = {
    mode: mode || "edit",
    preset: o.preset || ((BRIDGE.config && BRIDGE.config.preset) || "semi_merge"),
    prevPreset: o.prevPreset || ((BRIDGE.config && BRIDGE.config.preset) || "semi_merge"),
    startBody: o.startBody || null,
    batchLabel: o.batchLabel || "",
    maxAutoCheckpoints: base.maxAutoCheckpoints,
    maxWrapupRounds: base.maxWrapupRounds,
    maxRepairsPerRound: base.maxRepairsPerRound,
    maxWallHours: base.maxWallHours,
    implTimeoutMin: base.implTimeoutMin,
    reviewTimeoutMin: base.reviewTimeoutMin
  };
  refreshHand();
}

function closeGuardrailModal(){
  if(BRIDGE && BRIDGE.guardrailModal){
    BRIDGE.guardrailModal = null;
    BRIDGE.pendingRedraw = false;
    refreshHand();
    return true;
  }
  return false;
}

function readGuardrailDraftValues(){
  var gm = BRIDGE.guardrailModal || currentGuardrailValues();
  if(typeof document !== "undefined"){
    var modal = document.querySelector && document.querySelector(".guardrail-modal");
    if(modal){
      var f1 = modal.querySelector('[data-gfield="maxAutoCheckpoints"]');
      var f2 = modal.querySelector('[data-gfield="maxWrapupRounds"]');
      var f3 = modal.querySelector('[data-gfield="maxRepairsPerRound"]');
      var f4 = modal.querySelector('[data-gfield="maxWallHours"]');
      var f5 = modal.querySelector('[data-gfield="implTimeoutMin"]');
      var f6 = modal.querySelector('[data-gfield="reviewTimeoutMin"]');
      if(f1) gm.maxAutoCheckpoints = f1.value;
      if(f2) gm.maxWrapupRounds = f2.value;
      if(f3) gm.maxRepairsPerRound = f3.value;
      if(f4) gm.maxWallHours = f4.value;
      if(f5) gm.implTimeoutMin = f5.value;
      if(f6) gm.reviewTimeoutMin = f6.value;
    }
  }
  var implMin = clampGuardrailInt(gm.implTimeoutMin, 5, 360, 90);
  var revMin = clampGuardrailInt(gm.reviewTimeoutMin, 5, 240, 40);
  return {
    maxAutoCheckpoints: clampGuardrailInt(gm.maxAutoCheckpoints, 1, 50, 3),
    maxWrapupRounds: clampGuardrailInt(gm.maxWrapupRounds, 1, 5, 2),
    maxRepairsPerRound: clampGuardrailInt(gm.maxRepairsPerRound, 1, 20, 6),
    maxWallHours: clampGuardrailInt(gm.maxWallHours, 1, 72, 6),
    implTimeoutSec: implMin * 60,
    reviewTimeoutSec: revMin * 60
  };
}

function renderBridgeGuardrailModal(){
  if(!isBridgeOnline() || !BRIDGE.guardrailModal) return "";
  var gm = BRIDGE.guardrailModal;
  var pNames = {
    manual: "手动派发",
    semi_merge: "半自动·停在合并",
    semi_wrapup: "半自动·停在收口",
    auto_batch: "全自动·本批闭环",
    auto_pipeline: "全自动·跨批流水线"
  };
  var title = gm.mode === "start"
    ? ("🛡 确认全自动推进护栏并启动" + (gm.batchLabel ? (" (" + gm.batchLabel + ")") : ""))
    : (gm.mode === "preset"
        ? ("🛡 切换至「" + (pNames[gm.preset] || gm.preset) + "」安全护栏确认")
        : "🛡 自动推进安全护栏参数设置");
  var confirmLbl = gm.mode === "start"
    ? "确认护栏并启动推进"
    : (gm.mode === "preset" ? "确认应用预设与护栏" : "保存护栏配置");
  return '<div class="guardrail-modal-backdrop">' +
    '<div class="guardrail-modal" role="dialog" aria-modal="true">' +
      '<div class="guardrail-hd">' +
        "<b>" + esc(title) + "</b>" +
        '<button type="button" class="close-pop" data-act="b-guardrail-cancel" title="取消并关闭 (Esc)">✕</button>' +
      "</div>" +
      '<div class="guardrail-desc">全自动模式下将自动执行审查通过分支合并与独立工作树「只验不修」批次收口（任何业务代码或门禁脚本篡改均强制拒收；启用前已落地的历史批次不会自动倒追）。请确认以下 6 项熔断护栏与单任务超时上限：</div>' +
      '<div class="guardrail-grid">' +
        '<div class="guardrail-field">' +
          '<label>连续自动检查点上限 (maxAutoCheckpoints)</label>' +
          '<input type="number" min="1" max="50" data-gfield="maxAutoCheckpoints" value="' + Number(gm.maxAutoCheckpoints) + '">' +
          "<span>1 ~ 50 批，达到后自动暂停确认</span>" +
        "</div>" +
        '<div class="guardrail-field">' +
          '<label>单批自动收口轮数上限 (maxWrapupRounds)</label>' +
          '<input type="number" min="1" max="5" data-gfield="maxWrapupRounds" value="' + Number(gm.maxWrapupRounds) + '">' +
          "<span>1 ~ 5 轮，防返工无限循环</span>" +
        "</div>" +
        '<div class="guardrail-field">' +
          '<label>单轮自动返工任务上限 (maxRepairsPerRound)</label>' +
          '<input type="number" min="1" max="20" data-gfield="maxRepairsPerRound" value="' + Number(gm.maxRepairsPerRound) + '">' +
          "<span>1 ~ 20 项，超出转人工接管</span>" +
        "</div>" +
        '<div class="guardrail-field">' +
          '<label>单次自动推进时长上限 (maxWallHours)</label>' +
          '<input type="number" min="1" max="72" data-gfield="maxWallHours" value="' + Number(gm.maxWallHours) + '">' +
          "<span>1 ~ 72 小时，超时安全停机</span>" +
        "</div>" +
        '<div class="guardrail-field">' +
          '<label>单任务实施超时上限 (implTimeoutSec)</label>' +
          '<input type="number" min="5" max="360" data-gfield="implTimeoutMin" value="' + Number(gm.implTimeoutMin != null ? gm.implTimeoutMin : 90) + '">' +
          "<span>5 ~ 360 分钟（默认 90 分钟）</span>" +
        "</div>" +
        '<div class="guardrail-field">' +
          '<label>单任务审查超时上限 (reviewTimeoutSec)</label>' +
          '<input type="number" min="5" max="240" data-gfield="reviewTimeoutMin" value="' + Number(gm.reviewTimeoutMin != null ? gm.reviewTimeoutMin : 40) + '">' +
          "<span>5 ~ 240 分钟（默认 40 分钟）</span>" +
        "</div>" +
      "</div>" +
      '<div class="guardrail-actions">' +
        '<button type="button" class="cp" data-act="b-guardrail-cancel">取消</button>' +
        '<button type="button" class="dp" data-act="b-guardrail-confirm">' + esc(confirmLbl) + "</button>" +
      "</div>" +
    "</div></div>";
}

function launchAutopilotRequest(startBody, batchLabel){
  var curM = startBody.scheduleMode || (typeof schedMode === "function" ? schedMode() : "checkpoint_first");
  bridgeFetch("/api/autopilot/start", "POST", startBody, function(err, st){
    if(err) return bridgeToast("启动自动推进失败: " + err, false);
    BRIDGE.autopilot = st;
    if(st && st.active === false && st.pausedReason){
      refreshHand();
      return bridgeToast(st.pausedReason, false);
    }
    var modeLabel = batchLabel
      ? (batchLabel + " 检查点围栏")
      : (curM === "rolling" ? "跨批滚动" : (st.pauseOnBatchComplete ? "当前检查点围栏" : "检查点优先·连续推进"));
    refreshHand();
    bridgeToast("已启动无冲突并发自动推进（" + modeLabel + "）", true);
  });
}

function isBridgeOnline(){
  return !!(BRIDGE && BRIDGE.connected && !BRIDGE.shutdown && BRIDGE.config && BRIDGE.discovery);
}

function offlineDocsDir(){
  if(typeof location === "undefined" || location.protocol !== "file:" || location.host) return null;
  var rawPath;
  try {
    rawPath = decodeURIComponent(location.pathname || "");
  } catch(e){
    return null;
  }
  rawPath = rawPath.replace(/\/index\.html$/i, "");
  if(/^\/[A-Za-z]:\//.test(rawPath)) rawPath = rawPath.slice(1);
  if(rawPath.length > 1 && !/^[A-Za-z]:\/$/.test(rawPath)) rawPath = rawPath.replace(/\/+$/, "");
  if(!rawPath || rawPath.indexOf("%") >= 0) return null;
  return rawPath;
}

function protocolOpenUrl(){
  var dir = offlineDocsDir();
  if(!dir) return null;
  return "unattended://open?docs=" + encodeURIComponent(dir);
}

function bridgeStartCmd(){
  var docsDir = offlineDocsDir() || ((typeof HDOCS === "string" && HDOCS) ? HDOCS : "<docs>");
  return 'node "' + docsDir + '/_run/run.js" bridge.py "' + docsDir + '" serve --open';
}

function bridgeRegisterCmd(){
  var docsDir = offlineDocsDir() || ((typeof HDOCS === "string" && HDOCS) ? HDOCS : "<docs>");
  return 'node "' + docsDir + '/_run/run.js" bridge.py "' + docsDir + '" register-protocol';
}

function teardownBridgeClient(){
  if(BRIDGE.es){
    try { BRIDGE.es.close(); } catch(e){}
    BRIDGE.es = null;
  }
  if(BRIDGE.logTimer){
    try { clearInterval(BRIDGE.logTimer); } catch(e){}
    BRIDGE.logTimer = null;
  }
  if(BRIDGE.protoTimer){
    try { clearTimeout(BRIDGE.protoTimer); } catch(e){}
    BRIDGE.protoTimer = null;
  }
  if(BRIDGE.focusOutTimer){
    try { clearTimeout(BRIDGE.focusOutTimer); } catch(e){}
    BRIDGE.focusOutTimer = null;
  }
}

function bridgeAgentCap(agentId){
  var list = (BRIDGE.discovery && BRIDGE.discovery.agents) || [];
  for(var i = 0; i < list.length; i++) if(list[i].id === agentId) return list[i];
  return null;
}

function bridgeModelEntry(cap, modelId){
  var models = (cap && cap.models) || [];
  for(var i = 0; i < models.length; i++) if(models[i].id === modelId) return models[i];
  return null;
}

function modelEffortSpec(cap, modelId){
  var entry = bridgeModelEntry(cap, modelId);
  if(entry){
    if(entry.supportsEffort === false || (Array.isArray(entry.effortLevels) && entry.effortLevels.length === 0)){
      return {levels: [], defaultEffort: "", effortless: true};
    }
    if(Array.isArray(entry.effortLevels) && entry.effortLevels.length > 0){
      var defM = entry.defaultEffort || (entry.effortLevels.indexOf("high") >= 0 ? "high" : entry.effortLevels[entry.effortLevels.length - 1]);
      return {levels: entry.effortLevels, defaultEffort: defM, effortless: false};
    }
  }
  var agLevels = (cap && cap.effortLevels) || [];
  var fallback = agLevels.length ? agLevels : ["low", "medium", "high"];
  var defAg = (cap && cap.defaultEffort && fallback.indexOf(cap.defaultEffort) >= 0) ? cap.defaultEffort : (fallback.indexOf("high") >= 0 ? "high" : fallback[fallback.length - 1]);
  return {levels: fallback, defaultEffort: defAg, effortless: false};
}

function resolveEffortForModel(cap, modelId, requested){
  var spec = modelEffortSpec(cap, modelId);
  if(spec.effortless) return "";
  var req = String(requested || "").trim();
  if(req && spec.levels.indexOf(req) >= 0) return req;
  return spec.defaultEffort;
}

function renderEffortOptionsHtml(spec, curEffort){
  if(spec.effortless){
    return '<option value="" selected>无档位</option>';
  }
  return spec.levels.map(function(lv){
    return '<option value="' + esc(lv) + '"' + (lv === curEffort ? " selected" : "") + ">" + esc(lv) + "</option>";
  }).join("");
}

function syncEffortSelectDom(selectEl, cap, modelId, requested){
  if(!selectEl) return "";
  var spec = modelEffortSpec(cap, modelId);
  var chosen = resolveEffortForModel(cap, modelId, requested);
  selectEl.disabled = !!spec.effortless;
  selectEl.title = spec.effortless ? "当前模型不支持思考档位参数，派发时不传档位" : "思考/推理档位";
  selectEl.innerHTML = renderEffortOptionsHtml(spec, chosen);
  selectEl.value = chosen;
  return chosen;
}

function effectiveRoute(taskId, role){
  if(!isBridgeOnline()) return null;
  var rKey = role === "resume" ? "impl" : role;
  var ovMap = (BRIDGE.config.taskOverrides || {})[taskId] || {};
  var ov = ovMap[role] || ovMap[rKey] || null;
  var base = (BRIDGE.config.roleRoutes || {})[role] || (BRIDGE.config.roleRoutes || {})[rKey] || null;
  var chosen = ov || base;
  if(!chosen) return null;
  var cap = bridgeAgentCap(chosen.agent);
  var curModel = chosen.model || (cap && cap.defaultModel) || "";
  var curEffort = cap ? resolveEffortForModel(cap, curModel, chosen.effort) : (chosen.effort || "");
  return {
    agent: chosen.agent,
    model: curModel,
    effort: curEffort,
    overridden: !!ov,
    ready: isAgentReadyForDispatch(cap),
    cap: cap
  };
}

function shortModelLabel(m){
  var s = String(m || "");
  if(s.charAt(0) === "["){
    try {
      var tup = JSON.parse(s);
      if(Array.isArray(tup) && tup.length >= 2) s = String(tup[1] || tup[0] || s);
    } catch(e){}
  }
  var slash = s.lastIndexOf("/");
  if(slash >= 0 && s.length > 22) s = s.slice(slash + 1);
  return s.length > 22 ? s.slice(0, 21) + "…" : s;
}

function inferModelFamilyJs(agent, model){
  var p = String(model || "").trim().toLowerCase();
  if(p.charAt(0) === "["){
    try {
      var arr = JSON.parse(String(model || "").trim());
      if(Array.isArray(arr) && arr.length) p = String(arr[arr.length - 1] || "").toLowerCase();
    } catch(e){}
  }
  var sl = p.lastIndexOf("/");
  if(sl >= 0 && sl + 1 < p.length) p = p.slice(sl + 1);
  if(p.indexOf("claude") >= 0 || p.indexOf("sonnet") >= 0 || p.indexOf("opus") >= 0 || p.indexOf("haiku") >= 0) return "anthropic";
  if(p.indexOf("gpt-") >= 0 || p.indexOf("gpt") === 0 || p.indexOf("codex") >= 0 || /^o[134]/.test(p)) return "openai";
  if(p.indexOf("gemini") >= 0) return "google";
  if(p.indexOf("deepseek") >= 0) return "deepseek";
  if(p.indexOf("grok") >= 0) return "xai";
  if(p.indexOf("qwen") >= 0) return "qwen";
  if(p.indexOf("glm") >= 0) return "zhipu";
  if(p.indexOf("kimi") >= 0 || p.indexOf("moonshot") >= 0) return "moonshot";
  if(p.indexOf("minimax") >= 0) return "minimax";
  var map = {claude:"anthropic", codex:"openai", antigravity:"google", gemini:"google", dsh:"deepseek", grok:"xai", "qwen-code":"qwen", kimi:"moonshot"};
  return map[agent] || String(agent || "").toLowerCase();
}

function isAgentVersionTooOld(a){
  return !!(a && a.installed !== false && a.catalogSource === "version_too_old");
}

function isAgentReadyForDispatch(a){
  if(!a) return false;
  if(a.installed === false) return false;
  if(isAgentVersionTooOld(a)) return false;
  if(a.authenticated === false) return false;
  return true;
}

function agentStatusSuffix(a){
  if(!a || a.installed === false) return " (未装)";
  if(isAgentVersionTooOld(a)) return " (版本过低)";
  if(a.authenticated === false) return " (未登录)";
  return " ✓";
}

function agentNotReadyReason(a){
  if(!a || a.installed === false) return "未安装";
  if(isAgentVersionTooOld(a)) return "版本过低，请先升级";
  if(a.authenticated === false) return "未登录";
  return "";
}

function renderAgentDiagnosticHtml(cap){
  if(!cap) return "";
  if(cap.installed === false){
    return '<div class="berr">✕ 未安装：<code>' + esc(cap.loginHint || "") + "</code></div>";
  }
  if(isAgentVersionTooOld(cap)){
    var verNote = String(cap.note || ("当前版本 " + (cap.version || "未知") + " 低于最低 ACP 版本要求"));
    var upg = String(cap.loginHint || "");
    var codeTail = "";
    if(upg){
      codeTail = verNote.indexOf(upg) < 0
        ? (' · 升级命令：<code>' + esc(upg) + "</code>")
        : (' <code>' + esc(upg) + "</code>");
    }
    return '<div class="berr">⚠️ 版本过低：' + esc(verNote) + codeTail + "</div>";
  }
  if(cap.authenticated === false){
    return '<div class="berr">⚠️ 未登录：请先执行 <code>' + esc(cap.loginHint || "") + "</code> 再点刷新模型</div>";
  }
  return "";
}

function mergeRoomCatalogAgents(draftAgents){
  var seen = {};
  var readyList = [];
  var unreadyList = [];
  function pushMerged(src, allowUninstalled){
    if(!src || !src.id || seen[src.id]) return;
    var live = bridgeAgentCap(src.id);
    var merged = Object.assign({}, src);
    if(live){
      merged.displayName = live.displayName || merged.displayName || merged.id;
      merged.installed = live.installed;
      merged.authenticated = live.authenticated;
      merged.catalogSource = live.catalogSource || merged.catalogSource || "";
      merged.version = live.version != null ? live.version : merged.version;
      merged.note = live.note != null ? live.note : merged.note;
      merged.loginHint = live.loginHint || merged.loginHint || "";
      if((!merged.models || !merged.models.length) && live.models && live.models.length){
        merged.models = live.models;
      }
      if(!merged.defaultModel && live.defaultModel) merged.defaultModel = live.defaultModel;
    }
    if(!allowUninstalled && merged.installed === false) return;
    seen[merged.id] = true;
    if(isAgentReadyForDispatch(merged)) readyList.push(merged);
    else unreadyList.push(merged);
  }
  (draftAgents || []).forEach(function(a){ pushMerged(a, true); });
  ((BRIDGE.discovery && BRIDGE.discovery.agents) || []).forEach(function(a){
    if(a && a.installed) pushMerged(a, false);
  });
  return readyList.concat(unreadyList);
}

function renderBuildCachePanel(){
  var bc = (BRIDGE.config && BRIDGE.config.buildCache) || {};
  var rootVal = (BRIDGE.bcRootDraft !== null && BRIDGE.bcRootDraft !== undefined) ? BRIDGE.bcRootDraft : (bc.rootDir || "");
  var modeNow = bc.mode || "per_slot";
  var mode = ["per_slot", "shared"].map(function(m){
    return '<option value="' + m + '"' + (m === modeNow ? " selected" : "") + ">" + (m === "shared" ? "共享单目录" : "按槽位复用") + "</option>";
  }).join("");
  var ingestNow = (BRIDGE.config && BRIDGE.config.reviewIngest) === "off" ? "off" : "on";
  return '<div class="broute"><span class="rlbl">构建缓存</span>' +
    '<input type="text" data-bcfield="rootDir" value="' + esc(rootVal) + '" placeholder="非系统盘缓存根目录，如 E:/unattended-cache（留空=关闭）" title="代理的构建目录和临时目录放到这里；留空时不改变任何行为" style="min-width:280px">' +
    '<select data-bcfield="mode" title="按槽位复用：每个并发槽位一份缓存，无锁排队；共享单目录：最省盘，但并发时互相等 .cargo-lock">' + mode + "</select>" +
    '<span class="rlbl">审查代记</span>' +
    '<select data-bcfield="reviewIngest" title="审查员漏敲 record-review 时，桥接按结尾的 review-verdict 结论块代记（通过全部护栏才记）">' +
      '<option value="on"' + (ingestNow === "on" ? " selected" : "") + ">开</option>" +
      '<option value="off"' + (ingestNow === "off" ? " selected" : "") + ">关</option></select></div>";
}

function renderRoleSelector(roleKey, roleTitle){
  var isFallback = roleKey === "fallbackReview";
  var rr = (isFallback ? (BRIDGE.config && BRIDGE.config.fallbackReviewRoute) : ((BRIDGE.config && BRIDGE.config.roleRoutes) || {})[roleKey]) || {agent:"", model:"", effort:"high"};
  if(isFallback && !(rr.agent && rr.model)){
    return '<div class="broute"><span class="rlbl">' + esc(roleTitle) + '</span>' +
      '<button class="cp" type="button" data-act="b-fallback-set" title="审查因缺记录、异常退出或超时自动重试时，改用这个模型重审一次；不设置则用原模型重试一次">设置备用审查模型</button></div>';
  }
  var agents = (BRIDGE.discovery && BRIDGE.discovery.agents) || [];
  var cap = bridgeAgentCap(rr.agent) || agents[0] || null;
  var curAgent = cap ? cap.id : rr.agent;
  var models = (cap && cap.models) || [];
  var curModel = rr.model || (cap && cap.defaultModel) || (models[0] && models[0].id) || "";
  var efSpec = modelEffortSpec(cap, curModel);
  var curEffort = resolveEffortForModel(cap, curModel, rr.effort);

  var agOpts = agents.map(function(a){
    var mark = agentStatusSuffix(a);
    return '<option value="' + esc(a.id) + '"' + (a.id === curAgent ? " selected" : "") + ">" + esc(a.displayName + mark) + "</option>";
  }).join("");

  var hasCurModel = models.some(function(m){ return m.id === curModel; });
  var mOpts = (!hasCurModel && curModel ? '<option value="' + esc(curModel) + '" selected>' + esc(curModel) + "</option>" : "") +
    models.map(function(m){
      return '<option value="' + esc(m.id) + '"' + (m.id === curModel ? " selected" : "") + ">" + esc(m.label || m.id) + "</option>";
    }).join("");
  if(!mOpts) mOpts = '<option value="">(点 + 添加模型)</option>';

  var efOpts = renderEffortOptionsHtml(efSpec, curEffort);
  var efAttrs = efSpec.effortless
    ? ' disabled title="当前模型不支持思考档位参数，派发时不传档位"'
    : ' title="思考/推理档位"';

  var sameFamilyBadge = "";
  if(roleKey === "batch" && curAgent && curModel){
    var implRt = ((BRIDGE.config && BRIDGE.config.roleRoutes) || {}).impl;
    if(implRt && implRt.agent && implRt.model && inferModelFamilyJs(implRt.agent, implRt.model) === inferModelFamilyJs(curAgent, curModel)){
      sameFamilyBadge = '<span class="btag" style="color:var(--warn);border-color:#E5D3A6" title="当前收口与实施属于同一模型家族（标记后放行，建议有多家族时选用异构模型）">同源收口</span>';
    }
  }

  var warn = renderAgentDiagnosticHtml(cap);

  return '<div class="broute"><span class="rlbl">' + esc(roleTitle) + "</span>" +
    '<select data-brole="' + roleKey + '" data-bfield="agent" title="选择 Agent CLI">' + agOpts + "</select>" +
    '<select data-brole="' + roleKey + '" data-bfield="model" title="显式指定执行模型">' + mOpts + "</select>" +
    '<button class="cp" type="button" data-act="b-addmodel" data-brole="' + roleKey + '" title="手动补充自定义模型 ID">+模型</button>' +
    '<select data-brole="' + roleKey + '" data-bfield="effort"' + efAttrs + ">" + efOpts + "</select>" +
    sameFamilyBadge +
    (isFallback ? '<button class="cp" type="button" data-act="b-fallback-clear" title="清除备用审查模型，重试时沿用原模型">清除</button>' : "") +
    warn + "</div>";
}

function bridgeWrapupInfo(batchIdx){
  var list = BRIDGE.snapshot && BRIDGE.snapshot.wrapup;
  if(Array.isArray(list)){
    for(var i = 0; i < list.length; i++){
      if(Number(list[i].batchIndex) === Number(batchIdx)) return list[i];
    }
  }
  return null;
}

function renderOnlineBatchWrapupBtn(batchIdx, full, rec, notLanded){
  if(!isBridgeOnline()) return "";
  var taskKey = "batch:" + batchIdx;
  var active = taskActiveRun(taskKey);
  var isRunning = active && (active.phase === "preparing" || active.phase === "running" || active.phase === "verifying");
  var wInfo = bridgeWrapupInfo(batchIdx);
  var rBatch = effectiveRoute(taskKey, "batch");
  var authBlocked = rBatch && !rBatch.ready;
  var pendingRepairs = (wInfo && wInfo.pendingRepairs) || [];

  var label = "▶ 派发收口";
  var disabled = false;
  var tip = "";
  if(isRunning){
    label = "⏳ 收口中…";
    disabled = true;
    tip = "本检查点正在独立收口工作树中执行收口核验";
  } else if(!full || (wInfo && wInfo.state === "unlanded")){
    label = "▶ 收口·差" + notLanded.length;
    disabled = true;
    tip = "还有 " + notLanded.length + " 个未落地：" + notLanded.slice(0, 12).join("、");
  } else if(pendingRepairs.length){
    label = "▶ 返工在途(" + pendingRepairs.length + ")";
    disabled = true;
    tip = "上一轮收口生成的返工任务尚未全部落地：" + pendingRepairs.join("、");
  } else if(authBlocked){
    disabled = true;
    tip = "收口角色 Agent (" + rBatch.agent + ") " + (agentNotReadyReason(rBatch.cap) || "未安装或未登录");
  } else if(rec && (rec.verdict === "clean" || rec.verdict === "fixed") && (!wInfo || wInfo.state === "wrapped_up")){
    label = "▶ 再收口一次";
    tip = "在独立收口工作树新开一轮收口记录并执行硬证据核验 (" + (rBatch ? rBatch.agent + " · " + rBatch.model : "Batch") + ")";
  } else {
    label = rec && rec.verdict === "open" ? "▶ 复收口" : "▶ 派发收口";
    tip = "自动快进检查、补齐主检出 head 证据、建立独立收口工作树并启动 " + (rBatch ? rBatch.agent + " · " + rBatch.model : "Batch Reviewer");
  }
  return '<button class="dp rev" type="button" data-act="b-dispatch" data-role="batch" data-task="' + esc(taskKey) + '"' +
    (disabled ? " disabled" : "") + ' title="' + esc(tip).replace(/"/g, "&quot;") + '">' + esc(label) + "</button>";
}

function renderBatchWrapupRunStrip(batchIdx){
  if(!isBridgeOnline()) return "";
  var taskKey = "batch:" + batchIdx;
  var run = taskActiveRun(taskKey);
  if(!run) return "";
  var p = run.phase;
  var stripCls = "run-strip" + (p === "completed" ? " ok" : (p === "needs_attention" ? " att" : (p === "failed" || p === "timed_out" || p === "stalled" || p === "interrupted" ? " err" : "")));
  var badge = {
    preparing: "⏳ 准备收口工作树", running: "🟢 收口运行中", verifying: "🔍 核验收口记录",
    completed: "✅ 收口已核验", needs_attention: "⚠️ 收口待接管", failed: "❌ 收口失败",
    timed_out: "⏱ 超时熔断", stalled: "🛑 静默僵死", stopped: "⏹ 已停止", interrupted: "⚡ 重启中断"
  }[p] || p;
  var runningNow = (p === "preparing" || p === "running" || p === "verifying");
  var logState = BRIDGE.openLogs[run.runId];
  var wInfo = bridgeWrapupInfo(batchIdx);
  var recId = (run.oracle && run.oracle.wrapupRecordId) || "";
  var alreadyLandedInMain = wInfo && recId && wInfo.latestRecordId === recId;
  var canMergeWrapup = (p === "completed" && run.oracle && run.oracle.verified && !alreadyLandedInMain);
  var homoBadge = (run.distinctFromImpl === false)
    ? '<span class="btag" style="color:var(--warn);border-color:#E5D3A6">同源收口</span>'
    : "";
  var html = '<div class="' + stripCls + '" data-wrapup-batch="' + batchIdx + '" data-run-strip="' + esc(run.runId) + '">' +
    "<b>" + badge + "</b>" +
    "<span>batch · " + esc(run.adapter) + " · <b>" + esc(run.agent + " / " + run.model) + "</b>" + (run.effort ? " (" + esc(run.effort) + ")" : "") + "</span>" +
    homoBadge +
    '<span class="rsum" title="' + esc(run.summaryLine || "") + '">' + esc(run.summaryLine || "") + "</span>" +
    (canMergeWrapup ? '<button class="dp rev" type="button" data-act="b-mergewrapup" data-batch="' + batchIdx + '" data-record="' + esc(recId) + '" title="通过 gh 创建/合并收口记录 PR，快进主检出并同步投影与返工任务">🔀 合并收口记录</button>' : "") +
    '<button class="cp" type="button" data-act="b-log" data-run="' + esc(run.runId) + '">' + (logState && logState.open ? "收起日志" : "📄 日志") + "</button>" +
    '<button class="cp" type="button" data-act="b-takeover" data-run="' + esc(run.runId) + '" title="' + esc((run.takeover && run.takeover.resumeCommand) || "在本地终端接管该收口工作树会话") + '">🖥 接管</button>' +
    (runningNow ? '<button class="cp err" type="button" data-act="b-stop" data-run="' + esc(run.runId) + '">⏹ 停止</button>' : "") +
  "</div>";
  if(logState && logState.open){
    html += '<pre class="run-log" id="rlog-' + esc(run.runId) + '">' + esc(logState.text || "正在加载收口日志…") + "</pre>";
  }
  return html;
}

function renderBridgeBar(S){
  if(!isBridgeOnline()){
    if(BRIDGE.shutdown){
      return '<div class="bbar off"><span class="bstat">⚪ 服务已关闭，可关闭此页 · 下次可从离线 index.html 一键唤醒或双击同级 open-console 脚本</span>' +
        '<div class="bacts"><button class="cp" type="button" data-act="b-copycmd" title="' + esc(bridgeStartCmd()) + '">复制启动控制台命令</button></div></div>';
    }
    var pUrl = protocolOpenUrl();
    var regCmd = bridgeRegisterCmd();
    var protoBtn = pUrl
      ? '<a class="dp bproto" data-act="b-protocol" href="' + esc(pUrl) + '" title="' + esc("点击通过 unattended:// 一键唤醒在线交接台；如未注册协议，请先执行：" + regCmd + " 或双击同级 open-console.cmd/.command/.sh") + '">⚡ 启动在线交接台</a>'
      : "";
    var hintHtml = pUrl
      ? (BRIDGE.protoHint
          ? '<div class="bnote warn">未弹出在线页？首次使用请先执行 <code>' + esc(regCmd) + '</code> 注册协议，或直接双击同级 <code>open-console.cmd</code> / <code>.command</code> / <code>.sh</code>' +
            ' <button class="cp" type="button" data-act="b-copyreg" title="' + esc(regCmd) + '">复制注册协议命令</button></div>'
          : '<div class="bnote">首次点击无反应？请双击同级 <code>open-console.cmd</code> / <code>.command</code> / <code>.sh</code>，或先执行一次 <code>register-protocol</code>（悬停按钮查看完整命令）</div>')
      : "";
    return '<div class="bbar off"><div class="btop">' +
      '<span class="bstat">⚪ 离线查看/复制模式 · 启动本机 Rust 派发桥即可解锁「显式选模型 + 一键建工作树派发 + 检查点并发推进」</span>' +
      '<div class="bacts">' + protoBtn +
      '<button class="cp" type="button" data-act="b-copycmd" title="' + esc(bridgeStartCmd()) + '">复制启动控制台命令</button></div></div>' +
      hintHtml + "</div>";
  }
  var orca = BRIDGE.discovery.orca || {};
  var cfg = BRIDGE.config || {};
  var ap = BRIDGE.autopilot || {};
  var curMode = cfg.scheduleMode || (typeof schedMode === "function" ? schedMode() : "checkpoint_first");
  var pauseBatch = !!cfg.pauseOnBatchComplete;
  var modeBadge = (orca.installed && orca.running && cfg.preferOrca)
    ? '<span class="btag" title="通过 Orca CLI 4 步纳管工作树并拉起会话">容器: Orca CLI</span>'
    : '<span class="btag" title="直接通过 Rust JobObject/进程组托管本地官方 CLI">容器: 原生 CLI</span>';
  var concVal = Number.isInteger(cfg.maxConcurrency) ? cfg.maxConcurrency : (typeof laneCount === "function" ? laneCount() : 2);
  var concOpts = [1,2,3,4,5,6].map(function(n){
    return '<option value="' + n + '"' + (concVal === n ? " selected" : "") + ">并发 " + n + "</option>";
  }).join("");
  var rwVal = cfg.maxReworkRounds != null ? Number(cfg.maxReworkRounds) : 1;
  var rwOpts = [0,1,2,3].map(function(n){
    return '<option value="' + n + '"' + (rwVal === n ? " selected" : "") + ">返工≤" + n + "轮</option>";
  }).join("");
  var curPreset = cfg.preset || "semi_merge";
  var presetDefs = [
    ["manual", "预设: 手动单任务"],
    ["semi_merge", "预设: 半自动·停在合并 (默认)"],
    ["semi_wrapup", "预设: 半自动·停在收口"],
    ["auto_batch", "预设: 全自动·单批"],
    ["auto_pipeline", "预设: 全自动·流水线"]
  ];
  var presetOpts = presetDefs.map(function(pair){
    return '<option value="' + pair[0] + '"' + (curPreset === pair[0] ? " selected" : "") + ">" + esc(pair[1]) + "</option>";
  }).join("");
  var repoDiag = BRIDGE.snapshot && BRIDGE.snapshot.repoDiagnostic;
  var repoDiagHtml = repoDiag
    ? '<div class="bnote warn" data-repo-diag="' + esc(repoDiag.code || "") + '">⚠️ ' + esc(repoDiag.message || "") +
      (repoDiag.suggestedCommand
        ? ' <code>' + esc(repoDiag.suggestedCommand) + '</code> <button class="cp" type="button" data-act="b-copyrepocmd" data-cmd="' + esc(repoDiag.suggestedCommand) + '">复制建仓命令</button>'
        : "") + "</div>"
    : "";
  var tkCard = ap.takeoverCard;
  var takeoverHtml = tkCard
    ? '<div class="bnote warn" data-takeover-card="' + esc(tkCard.checkpointId || "") + '">' +
      "🛑 <b>自动流水线停机接管 (" + esc(tkCard.checkpointId || "") + " · " + esc(tkCard.step || "") + ")</b>：" + esc(tkCard.reason || "") +
      (tkCard.missing && tkCard.missing.length ? "〔缺失/阻断: <code>" + esc(tkCard.missing.join(", ")) + "</code>〕" : "") +
      (tkCard.worktree ? "〔收口工作树: <code>" + esc(tkCard.worktree) + "</code>〕" : "") +
      ' <button class="cp" type="button" data-act="b-autostart" title="人工处理完毕后按当前预设恢复自动推进">▶ 恢复推进</button></div>'
    : "";

  var toastHtml = BRIDGE.toast
    ? '<div class="btoast' + (BRIDGE.toastOk ? " ok" : "") + '">' + esc(BRIDGE.toast) + "</div>"
    : "";
  var apReason = (!ap.active && ap.pausedReason)
    ? '<span class="btag" style="color:var(--warn);border-color:#E5D3A6" title="' + esc(ap.pausedReason) + '">' + esc(ap.pausedReason) + "</span>"
    : (ap.active && ap.waitingReason
        ? '<span class="btag wait-pill">⏳ ' + esc(ap.waitingReason) + "</span>"
        : "");
  var defImpl = effectiveRoute("__default__", "impl");
  var autoDis = !defImpl || !defImpl.ready;
  var startLabel = pauseBatch
    ? "▶ 自动推进当前检查点"
    : (curMode === "rolling" ? "▶ 自动推进（跨批滚动）" : "▶ 自动推进（检查点优先）");
  var autoTitle = autoDis
    ? ("默认实施 Agent " + (defImpl && defImpl.cap ? agentNotReadyReason(defImpl.cap) : "未安装或未登录") + "，请先在下方处理并点刷新模型或切换实施 Agent")
    : (pauseBatch
        ? "仅并发派发当前活跃检查点内的无冲突就绪任务，本批全部落地后自动暂停以便收口"
        : "按上方窗口预测顺序无冲突并发推进，本批落齐且满足门禁时自动切入下一活跃检查点");

  return '<div class="bbar">' +
    '<div class="btop">' +
      '<span class="bstat">🟢 已连接 Rust 派发控制台</span>' + modeBadge +
      '<button class="cp" type="button" data-act="b-rediscover"' + (BRIDGE.refreshingModels ? " disabled" : "") + ' title="强制绕过缓存，实时重探本机全部 CLI 登录态、模型列表与每模型真实思考档位">' + (BRIDGE.refreshingModels ? "⏳ 刷新中…" : "🔄 刷新模型") + "</button>" +
      '<button class="cp" type="button" data-act="b-roomtoggle" title="开启 S1/S2/S5/S6 固定回合多子代理讨论房（强制实时探测并由用户显式确认各角色模型）">💬 讨论房</button>' +
      '<button class="cp" type="button" data-act="b-ghsync" title="执行 maintain_docs.py refresh 同步 GitHub PR/Merged 状态">同步 GitHub</button>' +
      '<button class="cp err" type="button" data-act="b-shutdown" title="安全停止所有在跑任务并关闭本机 Rust 服务">⏻ 关闭服务</button>' +
      apReason +
      '<div class="bctrl">' +
        '<select data-bfield="preset"' + (ap.active ? ' disabled title="自动推进运行期间已锁定推进预设，请先暂停推进后再切换"' : ' title="五档自动化推进预设（默认保持半自动·停在合并，与 v3.8.1 一致）"') + ">" + presetOpts + "</select>" +
        '<select data-bfield="maxConcurrency" title="自动推进最大并发工作树数（与窗口预测双向联动）">' + concOpts + "</select>" +
        '<select data-bfield="maxReworkRounds" title="审查结论为 rework 时自动触发续做的最大轮次上限">' + rwOpts + "</select>" +
        '<label class="bchk" title="实施硬证据核验通过后，自动派发异构审查角色"><input type="checkbox" data-bfield="autoReview"' + (cfg.autoReview ? " checked" : "") + (ap.active ? " disabled" : "") + ">自动送审</label>" +
        '<label class="bchk" title="默认关闭（停在待人工确认合并）；开启后审查 pass 且通过合并检查时自动执行合并"><input type="checkbox" data-bfield="autoMerge"' + (cfg.autoMerge ? " checked" : "") + (ap.active ? " disabled" : "") + ">pass自动合并</label>" +
        '<label class="bchk" title="勾选后跑完当前活跃检查点即自动停下提示收口；默认不勾选则满足门禁时自动连续推进下一检查点"><input type="checkbox" data-bfield="pauseOnBatchComplete"' + (pauseBatch ? " checked" : "") + (ap.active ? " disabled" : "") + ">本批落齐暂停收口</label>" +
        '<button class="cp" type="button" data-act="b-guardrail-open" title="查看并配置 4 项自动推进安全护栏上限">🛡 护栏</button>' +
        (ap.active
          ? '<button class="dp warn" type="button" data-act="b-autopause">⏸ 暂停推进 (已派 ' + (ap.dispatchedCount || 0) + ")</button>"
          : '<button class="dp" type="button" data-act="b-autostart"' + (autoDis ? " disabled" : "") + ' title="' + esc(autoTitle) + '">' + startLabel + "</button>") +
      "</div>" +
    "</div>" +
    '<div class="broutes">' +
      renderRoleSelector("impl", "实施") +
      renderRoleSelector("review", "审查") +
      renderRoleSelector("bug", "查bug") +
      renderRoleSelector("batch", "收口") +
      renderRoleSelector("fallbackReview", "备用审查") +
      renderBuildCachePanel() +
    "</div>" +
    repoDiagHtml +
    renderBridgeRoomPanel() +
    renderBridgeGuardrailModal() +
    takeoverHtml +
    toastHtml +
  "</div>";
}

function renderBridgeRoomPanel(){
  if(!isBridgeOnline() || !BRIDGE.roomOpen) return "";
  var stg = BRIDGE.roomStage || "S2";
  var stgOpts = ["S1", "S2", "S5", "S6"].map(function(s){
    return '<option value="' + s + '"' + (s === stg ? " selected" : "") + ">" + s + "</option>";
  }).join("");
  var draft = BRIDGE.roomDraft;
  var latest = BRIDGE.roomLatest;
  var bodyHtml = "";

  if(draft && draft.roomId){
    var agents = mergeRoomCatalogAgents(draft.availableAgents || []);
    var hasUnreadyRoomPick = false;
    var rowsHtml = (draft.roles || []).map(function(r){
      var rid = r.id;
      var cur = (BRIDGE.roomSelections && BRIDGE.roomSelections[rid]) || (draft.recommendedRoles && draft.recommendedRoles[rid]) || {};
      var agObj = agents.filter(function(a){ return a.id === cur.agent; })[0] || agents[0] || null;
      if(!isAgentReadyForDispatch(agObj)) hasUnreadyRoomPick = true;
      var curAg = agObj ? agObj.id : "";
      var models = (agObj && agObj.models) || [];
      var mObj = models.filter(function(m){ return m.id === cur.model; })[0] || models[0] || null;
      var curMd = mObj ? mObj.id : "";
      var effs = (mObj && mObj.supportsEffort && Array.isArray(mObj.effortLevels)) ? mObj.effortLevels : [];
      var curEf = effs.length ? (effs.indexOf(cur.effort) >= 0 ? cur.effort : (mObj.defaultEffort || effs[effs.length - 1])) : "";

      var agOpts = agents.map(function(a){
        return '<option value="' + esc(a.id) + '"' + (a.id === curAg ? " selected" : "") + ">" + esc((a.displayName || a.id) + agentStatusSuffix(a)) + "</option>";
      }).join("");
      var mdOpts = models.length
        ? models.map(function(m){
            return '<option value="' + esc(m.id) + '"' + (m.id === curMd ? " selected" : "") + ">" + esc(m.label || m.id) + "</option>";
          }).join("")
        : '<option value="">(无可用模型)</option>';
      var efOpts = effs.length
        ? effs.map(function(lv){
            return '<option value="' + esc(lv) + '"' + (lv === curEf ? " selected" : "") + ">" + esc(lv) + "</option>";
          }).join("")
        : '<option value="">无档位</option>';
      var rowDiag = renderAgentDiagnosticHtml(agObj);

      return '<div class="room-role-row" data-rrole="' + esc(rid) + '">' +
        '<span class="rr-name">@' + esc(rid) + " · " + esc(r.title || rid) + "</span>" +
        '<select data-roomfield="agent" data-rrole="' + esc(rid) + '">' + agOpts + "</select>" +
        '<select data-roomfield="model" data-rrole="' + esc(rid) + '"' + (models.length ? "" : " disabled") + ">" + mdOpts + "</select>" +
        '<select data-roomfield="effort" data-rrole="' + esc(rid) + '"' + (effs.length ? "" : " disabled") + ">" + efOpts + "</select>" +
        rowDiag +
      "</div>";
    }).join("");

    var bEst = draft.budgetEstimate || {};
    var qHtml = (draft.questions || []).map(function(q){
      return "<li><b>" + esc(q.id) + "</b>: " + esc(q.title) + "</li>";
    }).join("");
    var confirmDis = BRIDGE.roomBusy || hasUnreadyRoomPick;
    var confirmTip = hasUnreadyRoomPick
      ? ' title="存在未就绪角色（版本过低或未登录），请先升级/登录或切换为已就绪 Agent"'
      : "";

    bodyHtml += '<div class="room-draft">' +
      '<div class="room-meta">房间 <b>' + esc(draft.roomId) + "</b> · 最多 " + (bEst.maxTotalTurns || 12) + " 回合（" + ((draft.limits && draft.limits.rounds) || 3) + " 轮 × " + ((draft.roles || []).length) + " 角色，单条 ≤ " + (bEst.maxOutputCharsPerTurn || 1200) + " 字，只读隔离）</div>" +
      (qHtml ? '<ul class="room-qs">' + qHtml + "</ul>" : "") +
      '<div class="room-roles">' + rowsHtml + "</div>" +
      '<div class="room-actions">' +
        '<label class="bchk"><input type="checkbox" data-roomfield="savePref"' + (BRIDGE.roomSavePref ? " checked" : "") + ">保存为本阶段推荐偏好（下次仍需显式确认）</label>" +
        '<button class="dp" type="button" data-act="b-roomconfirmstart"' + (confirmDis ? " disabled" : "") + confirmTip + ' data-room="' + esc(draft.roomId) + '">✅ 确认选模并启动讨论房</button>' +
      "</div>" +
    "</div>";
  }

  if(latest && latest.roomId){
    var lStatus = latest.status || (latest.execution && latest.execution.status) || "running";
    var cons = latest.consensus;
    var consItems = (cons && Array.isArray(cons.questions)) ? cons.questions.map(function(tq){
      return "<li><b>" + esc(tq.id) + " [" + esc(tq.resolution) + "]</b> → " + esc(tq.recommendedStance || "需升级人工/代理用户裁决") +
        (tq.objections && tq.objections.length ? "（异议 " + tq.objections.length + " 条）" : "") + "</li>";
    }).join("") : "";
    bodyHtml += '<div class="room-status">' +
      '<span>最近房间 <b>' + esc(latest.roomId) + "</b> 状态：<code>" + esc(lStatus) + "</code>" +
      (latest.stoppedThroughSequence != null ? "（停止水位线 seq=" + latest.stoppedThroughSequence + "）" : "") + "</span>" +
      (lStatus === "running" || lStatus === "starting"
        ? '<button class="cp err" type="button" data-act="b-roomstop" data-room="' + esc(latest.roomId) + '">⏹ 停止房间</button>'
        : "") +
      (consItems ? '<ul class="room-qs">' + consItems + "</ul>" : "") +
    "</div>";
  }

  return '<div class="room-panel">' +
    '<div class="room-hd">' +
      "<b>💬 多子代理讨论房间（开房前硬性显式选模 D17）</b>" +
      '<select data-roomfield="stage" title="选择存在争点的阶段（S3/S4 使用隔离草稿箱分章起草）">' + stgOpts + "</select>" +
      '<button class="cp" type="button" data-act="b-roomplan"' + (BRIDGE.roomBusy ? " disabled" : "") + ">🔍 实时探测并规划选模</button>" +
      '<button class="cp" type="button" data-act="b-roomtoggle">收起</button>' +
    "</div>" +
    (bodyHtml || '<div class="room-empty">点击「实时探测并规划选模」，将绕过缓存执行实时 doctor 并列出各角色的 Agent、模型与思考档位供您显式确认。</div>') +
  "</div>";
}

function renderTaskRoutePill(taskId, st, landed){
  if(!isBridgeOnline() || landed) return "";
  var focusRole = (st === "doing" || st === "review" || st === "recheck") ? "review" : "impl";
  var rt = effectiveRoute(taskId, focusRole);
  if(!rt) return "";
  var cls = "route-pill" + (rt.overridden ? " ov" : "") + (!rt.ready ? " bad" : "");
  var effPart = rt.effort ? (" · " + rt.effort) : "";
  var label = rt.agent + " · " + shortModelLabel(rt.model) + effPart + (rt.overridden ? " ★" : " ✎");
  var tip = (rt.overridden ? "本任务已单独覆写路由" : "继承顶栏默认路由") +
    "（" + focusRole + ": " + rt.agent + " / " + rt.model + " / " + (rt.effort || "无档位") + "）— 点击按任务复杂度临时切换模型";
  return '<button class="' + cls + '" type="button" data-act="b-taskroute" data-task="' + esc(taskId) + '" title="' + esc(tip) + '">' + esc(label) + "</button>";
}

function taskActiveRun(taskId){
  var runs = BRIDGE.runs || [];
  for(var i = 0; i < runs.length; i++){
    if(runs[i].taskId === taskId) return runs[i];
  }
  return null;
}

function bridgeSchedInfo(taskId, adm){
  var tasks = BRIDGE.snapshot && BRIDGE.snapshot.scheduling && BRIDGE.snapshot.scheduling.tasks;
  if(Array.isArray(tasks)){
    for(var i = 0; i < tasks.length; i++){
      if(tasks[i].id === taskId) return tasks[i];
    }
  }
  if(typeof computeSchedule === "function"){
    var S = computeSchedule({windowCount: typeof laneCount === "function" ? laneCount() : 2, mode: typeof schedMode === "function" ? schedMode() : "checkpoint_first"});
    if(S && S.tasksById && S.tasksById[taskId]) return S.tasksById[taskId];
  }
  return {
    bridgeAllowed: !!(adm && adm.allowed),
    hardReasons: ((adm && adm.reasons) || []).map(function(r){ return r.code; }),
    stackParentTask: null,
    stackParentPr: null,
    stackDepth: 1,
    stackChain: [taskId],
    stackRemind: false
  };
}

function renderTaskDispatchBtns(taskId, st, adm, landed, preSched){
  if(!isBridgeOnline()) return "";
  var active = taskActiveRun(taskId);
  var isRunning = active && (active.phase === "preparing" || active.phase === "running" || active.phase === "verifying");
  var id = esc(taskId), out = "";
  var sched = preSched || bridgeSchedInfo(taskId, adm);

  var rImpl = effectiveRoute(taskId, "impl");
  var implAuthBlocked = rImpl && !rImpl.ready;
  if(!landed){
    var implDis = isRunning || !sched.bridgeAllowed || implAuthBlocked;
    var stackTag = sched.stackParentPr ? ("#" + sched.stackParentPr) : "";
    var implBtnText = stackTag
      ? ("▶ 栈上派发 (" + stackTag + (sched.stackRemind ? "·第" + sched.stackDepth + "层⚠" : "") + ")")
      : "▶ 派发实施";
    var implTitle = isRunning ? "该任务正在运行中"
      : implAuthBlocked ? ("所选 Agent (" + rImpl.agent + ") " + (agentNotReadyReason(rImpl.cap) || "未登录或未安装") + "，请先处理或切换模型")
      : !sched.bridgeAllowed ? (sched.hardReasons || []).join("；")
      : (stackTag
          ? ("接在唯一开放前置 " + sched.stackParentTask + " 的 PR " + stackTag + " 之上创建工作树并启动 " + (rImpl ? rImpl.agent + " · " + rImpl.model : "Agent") + (sched.stackRemind ? "（栈深第 " + sched.stackDepth + " 层，点击将确认提醒）" : ""))
          : ("一键准备 worktree 并启动 " + (rImpl ? rImpl.agent + " · " + rImpl.model + (rImpl.effort ? " (" + rImpl.effort + ")" : "") : "Agent")));
    var extraAttr = sched.stackParentPr
      ? (' data-parent-pr="' + sched.stackParentPr + '"' + (sched.stackRemind ? ' data-stack-remind="' + esc((sched.stackChain || []).join(" ← ")) + '" data-stack-depth="' + sched.stackDepth + '"' : ""))
      : "";
    out += '<button class="dp" type="button" data-act="b-dispatch" data-role="impl" data-task="' + id + '"' + extraAttr +
      (implDis ? ' disabled title="' + esc(implTitle).replace(/"/g, "&quot;") + '"' : ' title="' + esc(implTitle).replace(/"/g, "&quot;") + '"') + ">" + implBtnText + "</button>";
  }

  var revAttrs = roleButtonAttrs("review", taskId);
  var revContractBlocked = revAttrs.indexOf(" disabled") === 0;
  var rRev = effectiveRoute(taskId, "review");
  var revAuthBlocked = rRev && !rRev.ready;
  if(!landed || st === "recheck"){
    var revDis = isRunning || revContractBlocked || revAuthBlocked;
    var revTitle = revAuthBlocked ? ("审查 Agent (" + rRev.agent + ") " + (agentNotReadyReason(rRev.cap) || "未登录或未安装"))
      : ("启动异构审查: " + (rRev ? rRev.agent + " · " + rRev.model + (rRev.effort ? " (" + rRev.effort + ")" : "") : "Reviewer"));
    out += '<button class="dp rev" type="button" data-act="b-dispatch" data-role="review" data-task="' + id + '"' +
      (revDis ? " disabled" : "") + ' title="' + esc(revTitle).replace(/"/g, "&quot;") + '">▶ 审查</button>';
  }

  if(st === "doing" || st === "review" || st === "recheck"){
    var resAttrs = roleButtonAttrs("resume", taskId);
    var resBlocked = isRunning || resAttrs.indexOf(" disabled") === 0 || implAuthBlocked;
    out += '<button class="dp warn" type="button" data-act="b-dispatch" data-role="resume" data-task="' + id + '"' +
      (resBlocked ? " disabled" : "") + ' title="沿用原工作树与分支派发续做">▶ 续做</button>';
  }

  var bugAttrs = roleButtonAttrs("bug", taskId);
  var rBug = effectiveRoute(taskId, "bug");
  var bugAuthBlocked = rBug && !rBug.ready;
  var bugDis = isRunning || bugAttrs.indexOf(" disabled") === 0 || bugAuthBlocked;
  var bugTitle = bugAuthBlocked ? ("查bug Agent (" + rBug.agent + ") " + (agentNotReadyReason(rBug.cap) || "未登录或未安装"))
    : ("启动接缝/缺陷排查: " + (rBug ? rBug.agent + " · " + rBug.model + (rBug.effort ? " (" + rBug.effort + ")" : "") : "Bug Hunter"));
  out += '<button class="dp rev" type="button" data-act="b-dispatch" data-role="bug" data-task="' + id + '"' +
    (bugDis ? " disabled" : "") + ' title="' + esc(bugTitle).replace(/"/g, "&quot;") + '">▶ 查bug</button>';

  return out;
}

function renderTaskExtras(taskId, st){
  if(!isBridgeOnline()) return "";
  var html = "";
  if(BRIDGE.editTask === taskId){
    var draft = (BRIDGE.editDraft && BRIDGE.editDraft.taskId === taskId) ? BRIDGE.editDraft : null;
    var roleEdit = (draft && draft.role) || BRIDGE.editRole || ((st === "doing" || st === "review" || st === "recheck") ? "review" : "impl");
    var rt = effectiveRoute(taskId, roleEdit) || {agent:"", model:"", effort:"high"};
    var agents = (BRIDGE.discovery && BRIDGE.discovery.agents) || [];
    var selAgentId = (draft && draft.agent) || rt.agent;
    var cap = bridgeAgentCap(selAgentId) || agents[0] || null;
    var curAg = cap ? cap.id : selAgentId;
    var models = (cap && cap.models) || [];
    var curMd = (draft && draft.model !== undefined && draft.model !== null ? draft.model : rt.model) || (cap && cap.defaultModel) || (models[0] && models[0].id) || "";
    var efSpec = modelEffortSpec(cap, curMd);
    var rawEf = (draft && draft.effort !== undefined && draft.effort !== null) ? draft.effort : rt.effort;
    var curEf = resolveEffortForModel(cap, curMd, rawEf);
    var hasMd = models.some(function(m){ return m.id === curMd; });
    var mdOpts = (!hasMd && curMd ? '<option value="' + esc(curMd) + '" selected>' + esc(curMd) + "</option>" : "") +
      models.map(function(m){
        return '<option value="' + esc(m.id) + '"' + (m.id === curMd ? " selected" : "") + ">" + esc(m.label || m.id) + "</option>";
      }).join("");
    if(!mdOpts) mdOpts = '<option value="">(无可用模型)</option>';
    var efOpts = renderEffortOptionsHtml(efSpec, curEf);
    var efAttrs = efSpec.effortless
      ? ' disabled title="当前模型不支持思考档位参数，派发时不传档位"'
      : ' title="思考/推理档位"';
    var roleOpts = [["impl","实施/续做"],["review","审查"],["bug","查bug"]].map(function(pair){
      return '<option value="' + pair[0] + '"' + (pair[0] === roleEdit ? " selected" : "") + ">" + pair[1] + "</option>";
    }).join("");
    html += '<div class="route-editor" data-task="' + esc(taskId) + '" data-role="' + roleEdit + '">' +
      "<b>本任务路由覆写：</b>" +
      '<select data-tov="role" title="选择要覆写的角色">' + roleOpts + "</select>" +
      '<select data-tov="agent">' + agents.map(function(a){
        return '<option value="' + esc(a.id) + '"' + (a.id === curAg ? " selected" : "") + ">" + esc(a.displayName + agentStatusSuffix(a)) + "</option>";
      }).join("") + "</select>" +
      '<select data-tov="model">' + mdOpts + "</select>" +
      '<select data-tov="effort"' + efAttrs + ">" + efOpts + "</select>" +
      '<button class="dp" type="button" data-act="b-savetov" data-task="' + esc(taskId) + '" data-role="' + roleEdit + '">保存覆写</button>' +
      (rt.overridden ? '<button class="cp" type="button" data-act="b-cleartov" data-task="' + esc(taskId) + '" data-role="' + roleEdit + '">恢复继承默认</button>' : "") +
      '<button class="cp" type="button" data-act="b-closetov">关闭</button>' +
      '<div class="tov-diag">' + renderAgentDiagnosticHtml(cap) + "</div>" +
    "</div>";
  }

  var run = taskActiveRun(taskId);
  var taskRuns = (BRIDGE.runs || []).filter(function(r){ return r.taskId === taskId; }).slice().reverse();
  var sched = bridgeSchedInfo(taskId, admission(taskId));
  var landedNow = isLanded(taskId);

  if(taskRuns.length >= 2){
    var stepsHtml = taskRuns.map(function(tr, idx){
      var vTag = (tr.oracle && tr.oracle.reviewVerdict) ? (":" + tr.oracle.reviewVerdict) : "";
      var icon = tr.phase === "completed" ? "✓"
        : (tr.phase === "preparing" || tr.phase === "running" || tr.phase === "verifying") ? "…"
        : (tr.phase === "needs_attention") ? "⚠" : "✕";
      var scls = "trail-step" + (tr.phase === "completed" ? " ok" : tr.phase === "needs_attention" ? " att" : (tr.phase === "failed" || tr.phase === "timed_out" || tr.phase === "stalled" || tr.phase === "interrupted") ? " err" : "");
      return '<button class="' + scls + '" type="button" data-act="b-log" data-run="' + esc(tr.runId) + '" title="点击查看第 ' + (idx + 1) + ' 步日志（' + esc(tr.agent + " / " + tr.model) + '）">' +
        (idx + 1) + "." + esc(tr.role + vTag) + "(" + esc(tr.agent) + ") " + icon + "</button>";
    }).join('<span class="trail-arr">→</span>');
    html += '<div class="run-trail"><span class="tlbl">闭环轨迹:</span>' + stepsHtml + "</div>";
  }

  var passAwaitingMerge = !landedNow && (
    (sched && sched.mergeReady) ||
    (run && run.role === "review" && run.oracle && run.oracle.reviewVerdict === "pass")
  );

  if(run){
    var p = run.phase;
    var stripCls = "run-strip" + (p === "completed" ? " ok" : (p === "needs_attention" ? " att" : (p === "failed" || p === "timed_out" || p === "stalled" || p === "interrupted" ? " err" : "")));
    var badge = {
      preparing: "⏳ 准备中", running: "🟢 运行中", verifying: "🔍 核验证据",
      completed: "✅ 已核验", needs_attention: "⚠️ 待接管", failed: "❌ 失败",
      timed_out: "⏱ 超时熔断", stalled: "🛑 静默僵死", stopped: "⏹ 已停止", interrupted: "⚡ 重启中断"
    }[p] || p;
    var logState = BRIDGE.openLogs[run.runId];
    var runningNow = (p === "preparing" || p === "running" || p === "verifying");
    html += '<div class="' + stripCls + '" data-run-strip="' + esc(run.runId) + '">' +
      "<b>" + badge + "</b>" +
      "<span>" + esc(run.role) + " · " + esc(run.adapter) + " · <b>" + esc(run.agent + " / " + run.model) + "</b>" + (run.effort ? " (" + esc(run.effort) + ")" : "") + "</span>" +
      '<span class="rsum" title="' + esc(run.summaryLine || "") + '">' + esc(run.summaryLine || "") + "</span>" +
      (run.replyDraftFile && p === "needs_attention" && !runningNow ? '<button class="dp warn" type="button" data-act="b-adopt" data-run="' + esc(run.runId) + '" data-task="' + esc(taskId) + '" title="把审查会话末尾的返工意见采纳为结构化返工记录并按返工上限衔接续做">📝 采纳会话末尾返工意见</button>' : "") +
      (passAwaitingMerge && !runningNow ? '<button class="dp rev" type="button" data-act="b-merge" data-task="' + esc(taskId) + '" title="执行合并门禁核验并通过 gh 合并 PR / 官方栈，随后自动刷新状态补位下游任务">🔀 确认合并</button>' : "") +
      '<button class="cp" type="button" data-act="b-log" data-run="' + esc(run.runId) + '">' + (logState && logState.open ? "收起日志" : "📄 日志") + "</button>" +
      '<button class="cp" type="button" data-act="b-takeover" data-run="' + esc(run.runId) + '" title="' + esc((run.takeover && run.takeover.resumeCommand) || "在 Orca 或本地终端接管该工作树会话") + '">🖥 接管</button>' +
      (runningNow ? '<button class="cp err" type="button" data-act="b-stop" data-run="' + esc(run.runId) + '">⏹ 停止</button>' : "") +
    "</div>";
    if(logState && logState.open){
      html += '<pre class="run-log" id="rlog-' + esc(run.runId) + '">' + esc(logState.text || "正在加载运行日志…") + "</pre>";
    }
  } else if(passAwaitingMerge){
    html += '<div class="run-strip ok">' +
      "<b>✅ 待确认合并</b>" +
      '<span class="rsum">当前契约代码审查已通过 (round ' + ((sched && sched.codeReviewRound) || 1) + ')，核验 PR 无冲突后可一键合并落地</span>' +
      '<button class="dp rev" type="button" data-act="b-merge" data-task="' + esc(taskId) + '" title="执行合并门禁核验并通过 gh 合并 PR / 官方栈，随后自动刷新状态补位下游任务">🔀 确认合并</button>' +
    "</div>";
  }
  taskRuns.forEach(function(tr, idx){
    if(run && tr.runId === run.runId) return;
    var stLog = BRIDGE.openLogs[tr.runId];
    if(stLog && stLog.open){
      html += '<div class="hist-log" data-step="' + (idx + 1) + '"><b>[第 ' + (idx + 1) + " 步 · " + esc(tr.role + " / " + tr.agent) + ']</b><pre class="run-log" id="rlog-' + esc(tr.runId) + '" data-step="' + (idx + 1) + '">' + esc(stLog.text || "正在加载历史轮次运行日志…") + "</pre></div>";
    }
  });
  return html;
}

function bridgeToast(msg, ok){
  BRIDGE.toast = msg;
  BRIDGE.toastOk = !!ok;
  refreshHand();
}

function applyBridgeSnapshot(snap){
  if(!snap) return;
  BRIDGE.snapshot = snap;
  if(snap.runtime && typeof RT !== "undefined"){
    RT = snap.runtime;
    D.runtime = snap.runtime;
  }
  if(snap.batchRecords && typeof snap.batchRecords === "object"){
    D.batchRecords = snap.batchRecords;
    if(typeof BR !== "undefined") BR = snap.batchRecords;
  }
  if(Array.isArray(snap.tasks)){
    if(typeof DT !== "undefined" && DT) DT.tasks = snap.tasks;
    if(D.data) D.data.tasks = snap.tasks;
  }
  if(snap.handoff && typeof snap.handoff === "object"){
    D.handoff = Object.assign({}, D.handoff || {}, snap.handoff);
    if(typeof HC !== "undefined") HC = D.handoff;
    if(snap.handoff.effectivePaths && typeof TP !== "undefined") TP = snap.handoff.effectivePaths;
  }
  if(snap.styleLedger !== undefined){
    D.styleLedger = snap.styleLedger;
  }
  if(snap.manualIntents && typeof snap.manualIntents === "object" && typeof PG !== "undefined"){
    Object.keys(PG).forEach(function(k){
      if(!fileLanded(k) && !Object.prototype.hasOwnProperty.call(snap.manualIntents, k)) delete PG[k];
    });
    Object.keys(snap.manualIntents).forEach(function(k){
      if(!fileLanded(k)) PG[k] = snap.manualIntents[k];
    });
    if(typeof PKEY !== "undefined"){
      try {
        if(Object.keys(PG).length) localStorage.setItem(PKEY, JSON.stringify(PG));
        else localStorage.removeItem(PKEY);
      } catch(e){}
    }
  }
  if(snap.contextFiles) D.contextFiles = snap.contextFiles;
  if(typeof MEMO !== "undefined") MEMO = {};
}

function syncIntentToBridge(intentsObj, resetFlag){
  if(!isBridgeOnline()) return;
  bridgeFetch("/api/tasks/intent", "POST", {intents: intentsObj || {}, reset: !!resetFlag}, function(err, snap){
    if(!err && snap){ applyBridgeSnapshot(snap); refreshHand(); }
  });
}

function bridgeFetch(path, method, bodyObj, cb){
  if(typeof fetch !== "function" || BRIDGE.shutdown) return;
  if(BRIDGE.closing && path !== "/api/shutdown") return;
  var opts = {
    method: method || "GET",
    credentials: "same-origin",
    headers: {}
  };
  if(method === "POST"){
    opts.headers["Content-Type"] = "application/json";
    if(BRIDGE.csrf) opts.headers["X-Console-Token"] = BRIDGE.csrf;
    opts.body = JSON.stringify(bodyObj || {});
  }
  fetch(path, opts).then(function(r){
    return r.json().then(function(j){ cb(r.ok ? null : (j.detail || j.error || ("HTTP " + r.status)), j); });
  }).catch(function(err){
    cb(err && err.message ? err.message : "NETWORK_ERROR", null);
  });
}

function appendRunLogChunk(runId, chunk, nextOffset, fromHttpPoll){
  if(!runId || !chunk) return false;
  var st = BRIDGE.openLogs[runId];
  if(!st){
    st = {open: false, text: "", offset: 0, scrollTop: 0, pinnedBottom: true, inflight: false, pendingChunks: null};
    BRIDGE.openLogs[runId] = st;
  }
  if(!st.open) return false;
  if(st.inflight && !st.text && Number(st.offset || 0) === 0 && !fromHttpPoll){
    if(!Array.isArray(st.pendingChunks)) st.pendingChunks = [];
    st.pendingChunks.push({chunk: chunk, nextOffset: nextOffset});
    return true;
  }
  var hadRealText = !!st.text;
  if(nextOffset != null && Number.isFinite(Number(nextOffset))){
    var nextOffNum = Number(nextOffset);
    if(hadRealText && nextOffNum <= Number(st.offset || 0)) return false;
    st.offset = nextOffNum;
  }
  st.text = (st.text || "") + chunk;
  if(typeof document === "undefined") return true;
  var el = document.getElementById && document.getElementById("rlog-" + runId);
  if(!el) return true;
  var wasPinned = !hadRealText ? (st.pinnedBottom !== false) : isRunLogAtBottom(el);
  var prevTop = Number(el.scrollTop) || 0;
  if(!hadRealText){
    el.textContent = st.text;
  } else if(typeof document.createTextNode === "function" && typeof el.appendChild === "function"){
    el.appendChild(document.createTextNode(chunk));
  } else {
    el.textContent = st.text;
  }
  if(wasPinned){
    el.scrollTop = Number(el.scrollHeight) || 0;
    st.pinnedBottom = true;
    st.scrollTop = Number(el.scrollTop) || 0;
  } else {
    el.scrollTop = prevTop;
    st.pinnedBottom = false;
    st.scrollTop = prevTop;
  }
  return true;
}

function tryPatchRunStripInPlace(prevRun, nextRun){
  if(!prevRun || !nextRun || !nextRun.runId) return false;
  if(shouldDeferSseRedraw()) return false;
  if(prevRun.phase !== nextRun.phase) return false;
  if(prevRun.role !== nextRun.role || prevRun.agent !== nextRun.agent || prevRun.model !== nextRun.model || prevRun.effort !== nextRun.effort) return false;
  if(!!prevRun.replyDraftFile !== !!nextRun.replyDraftFile) return false;
  if(JSON.stringify(prevRun.oracle || null) !== JSON.stringify(nextRun.oracle || null)) return false;
  if(typeof document === "undefined" || !document.querySelector) return false;
  var stripEl = document.querySelector('[data-run-strip="' + nextRun.runId + '"]');
  if(!stripEl) return false;
  var rsumEl = stripEl.querySelector && stripEl.querySelector(".rsum");
  if(rsumEl){
    rsumEl.textContent = nextRun.summaryLine || "";
    if(rsumEl.setAttribute) rsumEl.setAttribute("title", nextRun.summaryLine || "");
    else rsumEl.title = nextRun.summaryLine || "";
  }
  var tkBtn = stripEl.querySelector && stripEl.querySelector('[data-act="b-takeover"]');
  if(tkBtn && nextRun.takeover && nextRun.takeover.resumeCommand){
    if(tkBtn.setAttribute) tkBtn.setAttribute("title", nextRun.takeover.resumeCommand);
    else tkBtn.title = nextRun.takeover.resumeCommand;
  }
  return true;
}

function pollOpenLogs(){
  if(!isBridgeOnline() || BRIDGE.closing || BRIDGE.shutdown) return;
  Object.keys(BRIDGE.openLogs).forEach(function(runId){
    var st = BRIDGE.openLogs[runId];
    if(!st || !st.open || st.inflight) return;
    var reqOffset = Number(st.offset || 0);
    st.inflight = true;
    bridgeFetch("/api/runs/" + encodeURIComponent(runId) + "/logs?offset=" + reqOffset, "GET", null, function(err, data){
      st.inflight = false;
      if(!st.open){
        st.pendingChunks = null;
        return;
      }
      if(!err && data && data.text && Number(st.offset || 0) === reqOffset){
        appendRunLogChunk(runId, data.text, data.nextOffset != null ? data.nextOffset : reqOffset, true);
      }
      if(Array.isArray(st.pendingChunks) && st.pendingChunks.length){
        var queued = st.pendingChunks.slice();
        st.pendingChunks = null;
        queued.forEach(function(item){
          if(item && item.chunk) appendRunLogChunk(runId, item.chunk, item.nextOffset, false);
        });
      }
      if(!err && data && data.totalBytes != null && Number(st.offset || 0) < Number(data.totalBytes) && data.text){
        pollOpenLogs();
      }
    });
  });
}

function bridgeClick(ev){
  var protoLink = ev.target.closest('[data-act="b-protocol"]');
  if(protoLink){
    // Allow native browser navigation for unattended:// without preventDefault
    if(typeof setTimeout === "function"){
      if(BRIDGE.protoTimer) try { clearTimeout(BRIDGE.protoTimer); } catch(e){}
      BRIDGE.protoTimer = setTimeout(function(){
        if(!isBridgeOnline() && !BRIDGE.shutdown){
          BRIDGE.protoHint = true;
          refreshHand();
        }
      }, 3000);
    }
    return true;
  }
  var copyRegBtn = ev.target.closest('[data-act="b-copyreg"]');
  if(copyRegBtn){
    copyText(bridgeRegisterCmd(), copyRegBtn);
    return true;
  }
  var copyCmdBtn = ev.target.closest('[data-act="b-copycmd"]');
  if(copyCmdBtn){
    copyText(bridgeStartCmd(), copyCmdBtn);
    return true;
  }
  var copyRepoBtn = ev.target.closest('[data-act="b-copyrepocmd"]');
  if(copyRepoBtn){
    copyText(copyRepoBtn.dataset.cmd || "", copyRepoBtn);
    return true;
  }
  if(!isBridgeOnline()) return false;

  var btn = ev.target.closest("[data-act]");
  if(!btn) return false;
  var act = btn.dataset.act;

  if(act === "b-shutdown"){
    var activeCount = (BRIDGE.runs || []).filter(function(r){
      return r && (r.phase === "preparing" || r.phase === "running" || r.phase === "verifying");
    }).length;
    var msg = activeCount > 0
      ? ("当前有 " + activeCount + " 个任务正在运行中，关闭服务将立刻终止其子进程树并退出本机控制台服务。确认关闭吗？")
      : "确认关闭本机在线交接台服务吗？关闭后需重新启动才能派发任务。";
    if(typeof confirm === "function" && !confirm(msg)) return true;
    btn.disabled = true;
    BRIDGE.closing = true;
    teardownBridgeClient();
    bridgeFetch("/api/shutdown", "POST", {}, function(){
      BRIDGE.shutdown = true;
      BRIDGE.connected = false;
      BRIDGE.csrf = "";
      BRIDGE.autopilot = null;
      BRIDGE.toast = "";
      refreshHand();
    });
    return true;
  }

  if(act === "b-rediscover"){
    if(BRIDGE.refreshingModels || btn.disabled) return true;
    btn.disabled = true;
    BRIDGE.refreshingModels = true;
    refreshHand();
    bridgeFetch("/api/models/refresh", "POST", {force: true}, function(err, rep){
      BRIDGE.refreshingModels = false;
      if(err) return bridgeToast("刷新模型目录失败: " + err, false);
      BRIDGE.discovery = rep;
      var ags = (rep && rep.agents) || [];
      var readyCnt = ags.filter(function(a){ return a.installed && a.authenticated; }).length;
      var modelCnt = ags.reduce(function(s, a){ return s + ((a.models && a.models.length) || 0); }, 0);
      bridgeToast("已实时刷新模型目录（就绪 " + readyCnt + " 个 CLI，共 " + modelCnt + " 个可用模型）", true);
    });
    return true;
  }
  if(act === "b-ghsync"){
    btn.disabled = true;
    bridgeFetch("/api/runtime/refresh", "POST", {github: true}, function(err, snap){
      btn.disabled = false;
      if(err) return bridgeToast("同步 GitHub 状态失败: " + err, false);
      applyBridgeSnapshot(snap);
      bridgeToast("已同步最新 GitHub PR / MERGED 状态", true);
    });
    return true;
  }
  if(act === "b-fallback-set" || act === "b-fallback-clear"){
    var rv = (BRIDGE.config.roleRoutes || {}).review;
    postBridgeConfig({fallbackReviewRoute: act === "b-fallback-clear" || !rv ? null : {agent: rv.agent, model: rv.model, effort: rv.effort}});
    refreshHand();
    return;
  }
  if(act === "b-addmodel"){
    var role = btn.dataset.brole;
    var rr = (BRIDGE.config.roleRoutes || {})[role];
    var ag = rr && rr.agent;
    if(!ag) return true;
    var m = typeof prompt === "function" ? prompt("输入要为 " + ag + " 添加的自定义模型 ID：") : "";
    if(m && m.trim()){
      var curList = ((BRIDGE.config.customModels || {})[ag] || []).slice();
      if(curList.indexOf(m.trim()) < 0) curList.push(m.trim());
      var patch = {customModels: {}, roleRoutes: {}};
      patch.customModels[ag] = curList;
      var capAdd = bridgeAgentCap(ag);
      patch.roleRoutes[role] = {agent: ag, model: m.trim(), effort: resolveEffortForModel(capAdd, m.trim(), rr.effort)};
      bridgeFetch("/api/config", "POST", patch, function(err, cfg){
        if(err) return bridgeToast("保存自定义模型失败: " + err, false);
        BRIDGE.config = cfg;
        bridgeFetch("/api/models", "GET", null, function(_, d){ if(d) BRIDGE.discovery = d; refreshHand(); });
      });
    }
    return true;
  }
  if(act === "b-taskroute"){
    var tid = btn.dataset.task;
    if(BRIDGE.editTask === tid){
      BRIDGE.editTask = null;
      BRIDGE.editRole = null;
      BRIDGE.editDraft = null;
    } else {
      BRIDGE.editTask = tid;
      BRIDGE.editRole = null;
      BRIDGE.editDraft = null;
    }
    refreshHand();
    return true;
  }
  if(act === "b-closetov"){
    BRIDGE.editTask = null;
    BRIDGE.editRole = null;
    BRIDGE.editDraft = null;
    refreshHand();
    return true;
  }
  if(act === "b-savetov"){
    var editor = btn.closest(".route-editor");
    if(!editor) return true;
    var tId = btn.dataset.task;
    var roleSelEl = editor.querySelector('[data-tov="role"]');
    var rKey = (roleSelEl && roleSelEl.value) || btn.dataset.role;
    var selAg = editor.querySelector('[data-tov="agent"]').value;
    var selMd = editor.querySelector('[data-tov="model"]').value;
    var selEf = editor.querySelector('[data-tov="effort"]').value;
    var p = {taskOverrides: {}};
    p.taskOverrides[tId] = {};
    p.taskOverrides[tId][rKey] = {agent: selAg, model: selMd, effort: selEf};
    BRIDGE.editTask = null;
    BRIDGE.editRole = null;
    BRIDGE.editDraft = null;
    bridgeFetch("/api/config", "POST", p, function(err, cfg){
      if(err) return bridgeToast("保存单任务模型覆写失败: " + err, false);
      BRIDGE.config = cfg;
      bridgeToast("已为 " + tId + " (" + rKey + ") 设定专属模型: " + selAg + " / " + selMd + (selEf ? " (" + selEf + ")" : " (无档位)"), true);
    });
    return true;
  }
  if(act === "b-cleartov"){
    var tId2 = btn.dataset.task, rKey2 = btn.dataset.role;
    var p2 = {taskOverrides: {}};
    p2.taskOverrides[tId2] = {};
    p2.taskOverrides[tId2][rKey2] = null;
    BRIDGE.editTask = null;
    BRIDGE.editRole = null;
    BRIDGE.editDraft = null;
    bridgeFetch("/api/config", "POST", p2, function(err, cfg){
      if(!err && cfg) BRIDGE.config = cfg;
      refreshHand();
    });
    return true;
  }
  if(act === "b-dispatch"){
    if(btn.disabled) return true;
    var dtid = btn.dataset.task, drole = btn.dataset.role;
    var parentPrAttr = btn.dataset.parentPr ? Number(btn.dataset.parentPr) : null;
    if(btn.dataset.stackRemind && typeof confirm === "function"){
      var okStack = confirm(
        "栈深提醒：任务 " + dtid + " 位于第 " + btn.dataset.stackDepth + " 层栈（" + btn.dataset.stackRemind + "）。\n" +
        "下层每次改动上层都需 rebase；确认继续接在开放 PR #" + parentPrAttr + " 之上起步派发吗？"
      );
      if(!okStack) return true;
    }
    btn.disabled = true;
    bridgeToast("正在准备 " + dtid + " 工作树并启动 Agent…", true);
    var reqBody = {taskId: dtid, role: drole};
    if(parentPrAttr) reqBody.parentPr = parentPrAttr;
    bridgeFetch("/api/dispatch", "POST", reqBody, function(err, rec){
      if(err) return bridgeToast("派发失败: " + err, false);
      upsertBridgeRun(rec);
      BRIDGE.openLogs[rec.runId] = {open: true, text: "", offset: 0, scrollTop: 0, pinnedBottom: true};
      if(drole === "impl" && stOf(dtid) === "todo") setSt(dtid, "doing");
      if(drole === "review" && stOf(dtid) === "doing") setSt(dtid, "review");
      bridgeToast("已派发 " + dtid + " → " + rec.agent + " · " + rec.model + (rec.effort ? " (" + rec.effort + ")" : ""), true);
      pollOpenLogs();
    });
    return true;
  }
  if(act === "b-autobatch"){
    var targetB = Number(btn.dataset.batch);
    if(!Number.isInteger(targetB) || targetB < 0) return true;
    var curM2 = typeof schedMode === "function" ? schedMode() : "checkpoint_first";
    var batchStartBody = {
      batchIndex: targetB,
      pauseOnBatchComplete: true,
      maxConcurrency: typeof laneCount === "function" ? laneCount() : 2,
      scheduleMode: curM2
    };
    var cfgB = BRIDGE.config || {};
    if(isFullAutoPreset(cfgB.preset) || cfgB.autoWrapup === "run" || cfgB.autoMerge){
      openGuardrailModal("start", {
        preset: cfgB.preset || "auto_batch",
        startBody: batchStartBody,
        batchLabel: checkpointId(targetB)
      });
      return true;
    }
    launchAutopilotRequest(batchStartBody, checkpointId(targetB));
    return true;
  }
  if(act === "b-lanedispatch"){
    if(btn.disabled) return true;
    var lIdx = Number(btn.dataset.lane);
    if(!Number.isInteger(lIdx) || lIdx < 0) return true;
    var curS = computeSchedule({windowCount: typeof laneCount === "function" ? laneCount() : 2, mode: typeof schedMode === "function" ? schedMode() : "checkpoint_first"});
    var cand = nextReadyTaskInLane(curS, lIdx);
    if(!cand){
      bridgeToast("窗口 " + (lIdx + 1) + " 当前没有立即可派的就绪任务", false);
      return true;
    }
    btn.disabled = true;
    var lReq = {taskId: cand.id, role: "impl"};
    if(cand.stackParentPr) lReq.parentPr = Number(cand.stackParentPr);
    bridgeToast("正在为窗口 " + (lIdx + 1) + " 派发下一就绪任务 " + cand.id + "…", true);
    bridgeFetch("/api/dispatch", "POST", lReq, function(err, rec){
      if(err) return bridgeToast("窗口派发失败: " + err, false);
      upsertBridgeRun(rec);
      BRIDGE.openLogs[rec.runId] = {open: true, text: "", offset: 0, scrollTop: 0, pinnedBottom: true};
      if(stOf(cand.id) === "todo") setSt(cand.id, "doing");
      bridgeToast("已派发窗口 " + (lIdx + 1) + " 任务 " + cand.id + " → " + rec.agent + " · " + rec.model, true);
      pollOpenLogs();
    });
    return true;
  }
  if(act === "b-guardrail-open"){
    openGuardrailModal("edit", {preset: (BRIDGE.config && BRIDGE.config.preset) || "semi_merge"});
    return true;
  }
  if(act === "b-guardrail-cancel"){
    closeGuardrailModal();
    return true;
  }
  if(act === "b-guardrail-confirm"){
    var gmNow = BRIDGE.guardrailModal;
    if(!gmNow) return true;
    var gVals = readGuardrailDraftValues();
    BRIDGE.guardrailModal = null;
    BRIDGE.pendingRedraw = false;
    if(gmNow.mode === "preset"){
      var pPreset = gmNow.preset;
      if(BRIDGE.config){
        BRIDGE.config.preset = pPreset;
        if(pPreset === "auto_batch"){
          BRIDGE.config.autoReview = true;
          BRIDGE.config.autoMerge = true;
          BRIDGE.config.autoWrapup = "run";
          BRIDGE.config.autoContinue = false;
          BRIDGE.config.pauseOnBatchComplete = true;
        } else if(pPreset === "auto_pipeline"){
          BRIDGE.config.autoReview = true;
          BRIDGE.config.autoMerge = true;
          BRIDGE.config.autoWrapup = "run";
          BRIDGE.config.autoContinue = true;
          BRIDGE.config.pauseOnBatchComplete = false;
        }
      }
      postBridgeConfig(Object.assign({preset: pPreset}, gVals));
      refreshHand();
      bridgeToast("已确认全自动预设与 6 项安全护栏参数", true);
      return true;
    }
    if(gmNow.mode === "start" && gmNow.startBody){
      postBridgeConfig(gVals);
      var mergedStart = Object.assign({}, gmNow.startBody, gVals);
      refreshHand();
      launchAutopilotRequest(mergedStart, gmNow.batchLabel);
      return true;
    }
    postBridgeConfig(gVals);
    refreshHand();
    bridgeToast("已保存并持久化 6 项自动推进护栏与超时上限", true);
    return true;
  }
  if(act === "b-autostart"){
    var curM = typeof schedMode === "function" ? schedMode() : "checkpoint_first";
    var startBody = {
      maxConcurrency: typeof laneCount === "function" ? laneCount() : 2,
      scheduleMode: curM,
      pauseOnBatchComplete: !!(BRIDGE.config && BRIDGE.config.pauseOnBatchComplete)
    };
    var cfgNow = BRIDGE.config || {};
    if(isFullAutoPreset(cfgNow.preset) || cfgNow.autoWrapup === "run" || cfgNow.autoMerge){
      openGuardrailModal("start", {
        preset: cfgNow.preset || "auto_pipeline",
        startBody: startBody,
        batchLabel: ""
      });
      return true;
    }
    launchAutopilotRequest(startBody, "");
    return true;
  }
  if(act === "b-autopause"){
    bridgeFetch("/api/autopilot/pause", "POST", {reason: "人工暂停"}, function(err, st){
      if(!err && st) BRIDGE.autopilot = st;
      bridgeToast("已暂停检查点自动新任务派发（在跑任务不受影响）", true);
    });
    return true;
  }
  if(act === "b-log"){
    var rid = btn.dataset.run;
    var cur = BRIDGE.openLogs[rid] || {open: false, text: "", offset: 0, scrollTop: 0, pinnedBottom: true, inflight: false, pendingChunks: null};
    cur.open = !cur.open;
    if(cur.open){
      if(cur.pinnedBottom === undefined) cur.pinnedBottom = true;
    } else {
      cur.text = "";
      cur.offset = 0;
      cur.inflight = false;
      cur.pendingChunks = null;
    }
    BRIDGE.openLogs[rid] = cur;
    refreshHand();
    if(cur.open) pollOpenLogs();
    return true;
  }
  if(act === "b-stop"){
    var srid = btn.dataset.run;
    bridgeFetch("/api/runs/" + encodeURIComponent(srid) + "/stop", "POST", {}, function(err, rec){
      if(err) return bridgeToast("停止失败: " + err, false);
      upsertBridgeRun(rec);
      bridgeToast("已终止会话并回收整棵子进程树", true);
    });
    return true;
  }
  if(act === "b-takeover"){
    var trid = btn.dataset.run;
    bridgeFetch("/api/runs/" + encodeURIComponent(trid) + "/takeover", "POST", {}, function(err, res){
      if(err) return bridgeToast("拉起接管失败: " + err, false);
      var msg = res.resumeCommand
        ? ("接管就绪（目录: " + res.worktree + "，命令: " + res.resumeCommand + "）")
        : ("已请求切换至 Orca 会话 (" + res.mode + ")");
      bridgeToast(msg, true);
    });
    return true;
  }
  if(act === "b-merge"){
    var mtid = btn.dataset.task;
    if(!mtid) return true;
    if(typeof confirm === "function"){
      var okMerge = confirm("确认将任务 " + mtid + " 的审查通过分支合并入主干并刷新下游排程吗？");
      if(!okMerge) return true;
    }
    btn.disabled = true;
    bridgeToast("正在核验合并门禁并合并 " + mtid + "…", true);
    bridgeFetch("/api/tasks/" + encodeURIComponent(mtid) + "/merge", "POST", {}, function(err, res){
      btn.disabled = false;
      if(err) return bridgeToast("确认合并未通过: " + err, false);
      if(res && res.snapshot) applyBridgeSnapshot(res.snapshot);
      bridgeToast("已完成 " + mtid + " 合并落地并自动刷新下游排程", true);
    });
    return true;
  }
  if(act === "b-mergewrapup"){
    var wbIdx = btn.dataset.batch;
    var wRecId = btn.dataset.record || "";
    if(wbIdx == null || wbIdx === "") return true;
    var wrapDisp = wRecId || ("CP-" + (Number(wbIdx) + 1));
    if(typeof confirm === "function"){
      var okWrapMerge = confirm("确认将批次收口记录 " + wrapDisp + " 合并入主干并刷新排程吗？");
      if(!okWrapMerge) return true;
    }
    btn.disabled = true;
    bridgeToast("正在核验并合并批次收口记录 " + wrapDisp + "…", true);
    bridgeFetch("/api/batches/" + encodeURIComponent(wbIdx) + "/merge-wrapup", "POST", {recordId: wRecId}, function(err, res){
      btn.disabled = false;
      if(err) return bridgeToast("合并收口记录未通过: " + err, false);
      if(res && res.snapshot) applyBridgeSnapshot(res.snapshot);
      bridgeToast("已合并收口记录 " + (res && res.recordId ? res.recordId : wRecId) + " 并刷新主检出排程", true);
    });
    return true;
  }
  if(act === "b-roomtoggle"){
    BRIDGE.roomOpen = !BRIDGE.roomOpen;
    if(BRIDGE.roomOpen && !BRIDGE.roomLatest){
      bridgeFetch("/api/rooms", "GET", null, function(err, res){
        if(!err && res && Array.isArray(res.rooms) && res.rooms[0]){
          BRIDGE.roomLatest = res.rooms[0];
          refreshHand();
        }
      });
    }
    refreshHand();
    return true;
  }
  if(act === "b-roomplan"){
    BRIDGE.roomBusy = true;
    refreshHand();
    bridgeToast("正在执行实时 doctor 探测并生成 " + (BRIDGE.roomStage || "S2") + " 讨论房选模草案…", true);
    bridgeFetch("/api/rooms/plan", "POST", {stage: BRIDGE.roomStage || "S2"}, function(err, draft){
      BRIDGE.roomBusy = false;
      if(err || !draft || !draft.roomId){
        refreshHand();
        return bridgeToast("规划讨论房失败: " + (err || "未知错误"), false);
      }
      BRIDGE.roomDraft = draft;
      BRIDGE.roomSelections = Object.assign({}, draft.recommendedRoles || {});
      refreshHand();
      bridgeToast("已获取实时模型目录，请逐角色确认选模后启动讨论房", true);
    });
    return true;
  }
  if(act === "b-roomconfirmstart"){
    var draftNow = BRIDGE.roomDraft;
    if(!draftNow || !draftNow.roomId) return true;
    var rolesPayload = {};
    var agentsList = draftNow.availableAgents || [];
    (draftNow.roles || []).forEach(function(r){
      var rid = r.id;
      var cur = (BRIDGE.roomSelections && BRIDGE.roomSelections[rid]) || (draftNow.recommendedRoles && draftNow.recommendedRoles[rid]) || {};
      var agObj = agentsList.filter(function(a){ return a.id === cur.agent; })[0] || agentsList[0];
      var mObj = agObj && (agObj.models || []).filter(function(m){ return m.id === cur.model; })[0] || (agObj && agObj.models && agObj.models[0]);
      var effs = (mObj && mObj.supportsEffort && Array.isArray(mObj.effortLevels)) ? mObj.effortLevels : [];
      var ef = effs.length ? (effs.indexOf(cur.effort) >= 0 ? cur.effort : (mObj.defaultEffort || effs[effs.length - 1])) : "";
      rolesPayload[rid] = {agent: agObj ? agObj.id : "", model: mObj ? mObj.id : "", effort: ef};
    });
    BRIDGE.roomBusy = true;
    refreshHand();
    bridgeFetch("/api/rooms/confirm", "POST", {
      roomId: draftNow.roomId,
      roles: rolesPayload,
      source: "console-ui",
      savePreference: !!BRIDGE.roomSavePref
    }, function(err, receipt){
      if(err || !receipt){
        BRIDGE.roomBusy = false;
        refreshHand();
        return bridgeToast("选模确认回执校验未过: " + (err || "未知错误"), false);
      }
      BRIDGE.roomLatest = {roomId: draftNow.roomId, stage: draftNow.stage, status: "starting"};
      bridgeFetch("/api/rooms/start", "POST", {roomId: draftNow.roomId, async: true}, function(err2){
        BRIDGE.roomBusy = false;
        if(err2){
          refreshHand();
          return bridgeToast("启动讨论房失败: " + err2, false);
        }
        BRIDGE.roomDraft = null;
        refreshHand();
        bridgeToast("已写入选模回执并在后台启动讨论房 " + receipt.roomId, true);
      });
    });
    return true;
  }
  if(act === "b-roomstop"){
    var stopRid = btn.dataset.room;
    if(!stopRid) return true;
    btn.disabled = true;
    bridgeFetch("/api/rooms/" + encodeURIComponent(stopRid) + "/stop", "POST", {reason: "交接台用户手动停止"}, function(err, st){
      btn.disabled = false;
      if(err) return bridgeToast("停止讨论房失败: " + err, false);
      BRIDGE.roomLatest = st;
      refreshHand();
      bridgeToast("已推进停止水位线并中止在跑回合 (seq=" + (st && st.stoppedThroughSequence) + ")", true);
    });
    return true;
  }
  if(act === "b-adopt"){
    var arid = btn.dataset.run;
    var atid = btn.dataset.task || "";
    if(!arid) return true;
    btn.disabled = true;
    bridgeToast("正在采纳 " + atid + " 会话末尾返工意见并核验…", true);
    bridgeFetch("/api/runs/" + encodeURIComponent(arid) + "/adopt-rework", "POST", {}, function(err, res){
      btn.disabled = false;
      if(err) return bridgeToast("采纳返工意见失败: " + err, false);
      if(res && res.runId) upsertBridgeRun(res);
      refreshHand();
      bridgeToast("已采纳 " + atid + " 返工意见", true);
    });
    return true;
  }
  return false;
}

function jumpToHandoffTask(taskId){
  if(typeof document === "undefined" || !taskId) return false;
  var box = document.getElementById("handbox");
  if(!box || typeof box.querySelector !== "function") return false;
  var BL = batchLayers(), bIdx = BL.lv[taskId];
  if(bIdx == null){
    var tObj = taskById(taskId);
    if(tObj && tObj.repair && Number.isInteger(Number(tObj.sourceBatch)) && Number(tObj.sourceBatch) >= 1){
      bIdx = Number(tObj.sourceBatch) - 1;
    }
  }
  if(bIdx != null && !box.querySelector('.hbatch[data-batch="' + bIdx + '"]')){
    if(expandViewToInclude(bIdx)){
      setBatchOpen(bIdx, true);
      refreshHand();
    }
  }
  var batchEl = bIdx != null ? box.querySelector('.hbatch[data-batch="' + bIdx + '"]') : null;
  if(!batchEl) batchEl = box.querySelector('.hbatch[data-batch="repair"]');
  if(batchEl){
    var bBody = batchEl.querySelector(".hbody");
    if(bBody && bBody.hidden){
      bBody.hidden = false;
      batchEl.classList.add("open");
      var tri = batchEl.querySelector(".tri");
      if(tri) tri.textContent = "▾";
      if(bIdx != null) setBatchOpen(bIdx, true);
    }
  }
  var row = box.querySelector('.htask[data-t="' + taskId + '"]');
  if(!row) return false;
  box.querySelectorAll(".htask.kb-focus").forEach(function(r){ r.classList.remove("kb-focus"); });
  row.classList.add("kb-focus");
  kbFocusId = taskId;
  if(row.scrollIntoView) row.scrollIntoView({behavior: "smooth", block: "center"});
  return true;
}

function postBridgeConfig(patch){
  if(!isBridgeOnline() || !BRIDGE.config) return;
  Object.keys(patch || {}).forEach(function(k){
    if(k === "roleRoutes" && patch.roleRoutes){
      BRIDGE.config.roleRoutes = Object.assign({}, BRIDGE.config.roleRoutes || {}, patch.roleRoutes);
    } else if(k === "buildCache" && patch.buildCache){
      BRIDGE.config.buildCache = Object.assign({}, BRIDGE.config.buildCache || {}, patch.buildCache);
    } else if(k !== "taskOverrides" && k !== "customModels"){
      BRIDGE.config[k] = patch[k];
    }
  });
  BRIDGE.cfgInflight = (BRIDGE.cfgInflight || 0) + 1;
  bridgeFetch("/api/config", "POST", patch, function(err, cfg){
    BRIDGE.cfgInflight = Math.max(0, (BRIDGE.cfgInflight || 1) - 1);
    if(!err && cfg && BRIDGE.cfgInflight === 0){
      BRIDGE.config = cfg;
      syncLocalSchedulePrefsFromConfig(cfg);
      refreshHand();
    }
  });
}

function swimClick(ev){
  var lnBtn = ev.target.closest('[data-act="lanes"]');
  if(lnBtn){
    var nextN = Number(lnBtn.dataset.n);
    if(Number.isInteger(nextN) && nextN >= 1 && nextN <= 6){
      if(typeof setLaneCount === "function") setLaneCount(nextN);
      if(isBridgeOnline() && BRIDGE.config){
        postBridgeConfig({maxConcurrency: nextN});
      }
      refreshHand();
    }
    return true;
  }
  var modeBtn = ev.target.closest('[data-act="schedmode"]');
  if(modeBtn){
    var nextMode = modeBtn.dataset.mode;
    if(nextMode === "checkpoint_first" || nextMode === "rolling"){
      if(typeof setSchedMode === "function") setSchedMode(nextMode);
      if(isBridgeOnline() && BRIDGE.config){
        postBridgeConfig({scheduleMode: nextMode});
      }
      refreshHand();
    }
    return true;
  }
  var scopeBtn = ev.target.closest('[data-act="swimscope"]');
  if(scopeBtn){
    var scVal = scopeBtn.dataset.scope;
    if(scVal === "all" && typeof swimScope === "function" && swimScope() === "all" && scopeBtn.classList && !scopeBtn.closest(".swim-seg")){
      scVal = "focus";
    }
    if(typeof setSwimScope === "function") setSwimScope(scVal);
    persistUiPrefsToBridge();
    refreshHand();
    return true;
  }
  var foldEl = ev.target.closest('[data-act="viewexpand"]');
  if(foldEl){
    var f0 = Number(foldEl.dataset.from), t0 = Number(foldEl.dataset.to);
    if(Number.isInteger(f0) && Number.isInteger(t0)){
      expandViewToInclude(f0, t0);
      setBatchOpen(f0, true);
      persistUiPrefsToBridge();
      refreshHand();
    }
    return true;
  }
  var cpJump = ev.target.closest('[data-act="jumpcp"]');
  if(cpJump){
    var cpIdx = Number(cpJump.getAttribute("data-batch") != null ? cpJump.getAttribute("data-batch") : cpJump.dataset.batch);
    if(Number.isInteger(cpIdx) && cpIdx >= 0){
      expandViewToInclude(cpIdx);
      setBatchOpen(cpIdx, true);
      persistUiPrefsToBridge();
      refreshHand();
      if(typeof document !== "undefined"){
        var hbox = document.getElementById("handbox");
        var bDom = hbox && hbox.querySelector && hbox.querySelector('.hbatch[data-batch="' + cpIdx + '"]');
        if(bDom && bDom.scrollIntoView) bDom.scrollIntoView({behavior: "smooth", block: "start"});
      }
    }
    return true;
  }
  var popClose = ev.target.closest('[data-act="swimpopclose"]');
  if(popClose){
    closeSwimPopover();
    return true;
  }
  var viewBtn = ev.target.closest('[data-act="swimview"]');
  if(viewBtn){
    if(typeof setSwimView === "function") setSwimView(viewBtn.dataset.view);
    persistUiPrefsToBridge();
    refreshHand();
    return true;
  }
  var drwBtn = ev.target.closest('[data-act="swimblocktoggle"]');
  if(drwBtn){
    SWIM_UI.drawerOpen = !SWIM_UI.drawerOpen;
    refreshHand();
    return true;
  }
  var moreBtn = ev.target.closest('[data-act="lanecardmore"]');
  if(moreBtn){
    var lk = String(moreBtn.dataset.lane || "");
    SWIM_UI.expandedCards[lk] = !SWIM_UI.expandedCards[lk];
    refreshHand();
    return true;
  }
  var jumpRow = ev.target.closest('[data-act="swimjump"]');
  if(jumpRow){
    if(SWIM_UI.popoverTask){
      SWIM_UI.popoverTask = null;
      if(BRIDGE) BRIDGE.pendingRedraw = false;
    }
    if(jumpToHandoffTask(jumpRow.dataset.task)) return true;
  }
  var svgJump = ev.target.closest("[data-swim-jump]");
  if(svgJump && !ev.altKey){
    var targetTid = svgJump.getAttribute("data-swim-jump");
    if(targetTid){
      kbFocusId = targetTid;
      SWIM_UI.popoverTask = (SWIM_UI.popoverTask === targetTid ? null : targetTid);
      if(typeof document !== "undefined" && document.getElementById("swimbox")){
        refreshHand();
      } else {
        jumpToHandoffTask(targetTid);
      }
      return true;
    }
  }
  return false;
}

function persistUiPrefsToBridge(){
  if(!isBridgeOnline() || !BRIDGE.config) return;
  var patch = {};
  if(typeof swimView === "function") patch.swimView = swimView();
  if(typeof handoffView === "function") patch.handoffView = handoffView();
  if(typeof batchOpenMap === "function") patch.batchOpenMap = batchOpenMap();
  postBridgeConfig(patch);
}

function notifyBatchOpenChanged(){
  persistUiPrefsToBridge();
}

function syncLocalSchedulePrefsFromConfig(cfg){
  if(!cfg) return;
  if(Number.isInteger(cfg.maxConcurrency) && cfg.maxConcurrency >= 1 && cfg.maxConcurrency <= 6 && typeof setLaneCount === "function"){
    setLaneCount(cfg.maxConcurrency);
  }
  if((cfg.scheduleMode === "checkpoint_first" || cfg.scheduleMode === "rolling") && typeof setSchedMode === "function"){
    setSchedMode(cfg.scheduleMode);
  }
  if((cfg.swimView === "timeline" || cfg.swimView === "cards") && typeof setSwimView === "function"){
    setSwimView(cfg.swimView);
  }
  if(cfg.handoffView && typeof cfg.handoffView === "object" && typeof setHandoffView === "function"){
    setHandoffView(cfg.handoffView);
  }
  if(cfg.batchOpenMap && typeof cfg.batchOpenMap === "object" && Object.keys(cfg.batchOpenMap).length > 0 && typeof BKEY !== "undefined" && typeof localStorage !== "undefined"){
    try { localStorage.setItem(BKEY, JSON.stringify(cfg.batchOpenMap)); } catch(e){}
  }
}

function upsertBridgeRun(rec){
  if(!rec || !rec.runId) return null;
  var idx = BRIDGE.runs.findIndex(function(x){ return x.runId === rec.runId; });
  var prev = idx >= 0 ? BRIDGE.runs[idx] : null;
  if(idx >= 0){
    BRIDGE.runs[idx] = rec;
  } else {
    BRIDGE.runs.forEach(function(old){
      if(old.taskId === rec.taskId && BRIDGE.openLogs[old.runId]){
        BRIDGE.openLogs[old.runId].open = false;
      }
    });
    BRIDGE.runs.unshift(rec);
  }
  return prev;
}

function isHandSelectFocused(){
  if(typeof document === "undefined" || !document.activeElement) return false;
  var ae = document.activeElement;
  var tag = ae.tagName ? String(ae.tagName).toUpperCase() : "";
  if(tag !== "SELECT" && tag !== "INPUT" && tag !== "TEXTAREA") return false;
  if(tag === "INPUT"){
    var tp = ae.type ? String(ae.type).toLowerCase() : "text";
    if(tp === "button" || tp === "submit" || tp === "reset") return false;
  }
  var box = document.getElementById && document.getElementById("handbox");
  var sw = document.getElementById && document.getElementById("swimbox");
  return !!((box && box.contains && box.contains(ae)) || (sw && sw.contains && sw.contains(ae)));
}

function hasUnsavedHandDraft(){
  if(!BRIDGE) return false;
  if(BRIDGE.bcRootDraft !== null && BRIDGE.bcRootDraft !== undefined){
    var savedRoot = String(((BRIDGE.config && BRIDGE.config.buildCache) || {}).rootDir || "");
    if(String(BRIDGE.bcRootDraft) !== savedRoot) return true;
  }
  return false;
}

function isGuardrailModalFocused(){
  if(typeof document === "undefined" || !document.activeElement) return false;
  var ae = document.activeElement;
  return !!(ae.closest && ae.closest(".guardrail-modal"));
}

function shouldDeferSseRedraw(){
  return isHandSelectFocused() || hasUnsavedHandDraft() || !!SWIM_UI.popoverTask || !!(BRIDGE && BRIDGE.guardrailModal) || isGuardrailModalFocused();
}

function flushOrDeferSseRedraw(){
  if(shouldDeferSseRedraw()){
    BRIDGE.pendingRedraw = true;
  } else {
    BRIDGE.pendingRedraw = false;
    refreshHand();
  }
}

function bridgeChange(ev){
  if(!isBridgeOnline()) return;
  var el = ev.target;
  if(el.dataset && el.dataset.gfield && BRIDGE.guardrailModal){
    var gf = el.dataset.gfield;
    BRIDGE.guardrailModal[gf] = el.value;
    return;
  }
  if(el.dataset && el.dataset.roomfield){
    var rf = el.dataset.roomfield;
    if(rf === "stage"){
      BRIDGE.roomStage = el.value;
      return;
    }
    if(rf === "savePref"){
      BRIDGE.roomSavePref = !!el.checked;
      return;
    }
    var rrole = el.dataset.rrole;
    if(rrole && BRIDGE.roomDraft){
      var agents = mergeRoomCatalogAgents(BRIDGE.roomDraft.availableAgents || []);
      var prev = Object.assign({}, (BRIDGE.roomSelections && BRIDGE.roomSelections[rrole]) || (BRIDGE.roomDraft.recommendedRoles && BRIDGE.roomDraft.recommendedRoles[rrole]) || {});
      if(rf === "agent"){
        var agPicked = agents.filter(function(a){ return a.id === el.value; })[0];
        var nextM = (agPicked && agPicked.defaultModel) || (agPicked && agPicked.models && agPicked.models[0] ? agPicked.models[0].id : "");
        var mPicked = agPicked && (agPicked.models || []).filter(function(m){ return m.id === nextM; })[0];
        var eList = (mPicked && mPicked.supportsEffort && mPicked.effortLevels) || [];
        prev = {agent: el.value, model: nextM, effort: eList.length ? (mPicked.defaultEffort || eList[eList.length - 1]) : ""};
      } else if(rf === "model"){
        var agCur = agents.filter(function(a){ return a.id === prev.agent; })[0];
        var mNew = agCur && (agCur.models || []).filter(function(m){ return m.id === el.value; })[0];
        var eList2 = (mNew && mNew.supportsEffort && mNew.effortLevels) || [];
        prev.model = el.value;
        prev.effort = eList2.length ? (eList2.indexOf(prev.effort) >= 0 ? prev.effort : (mNew.defaultEffort || eList2[eList2.length - 1])) : "";
      } else if(rf === "effort"){
        prev.effort = el.value;
      }
      BRIDGE.roomSelections[rrole] = prev;
      refreshHand();
    }
    return;
  }
  if(el.dataset && el.dataset.tov === "role"){
    BRIDGE.editRole = el.value;
    BRIDGE.editDraft = null;
    refreshHand();
    return;
  }
  if(el.dataset && el.dataset.tov === "agent"){
    var ed = el.closest(".route-editor");
    var cap = bridgeAgentCap(el.value);
    var nextMd = (cap && cap.defaultModel) || ((cap && cap.models && cap.models[0]) ? cap.models[0].id : "");
    var nextEf = resolveEffortForModel(cap, nextMd, "");
    var roleNow = (ed && ed.querySelector && ed.querySelector('[data-tov="role"]') && ed.querySelector('[data-tov="role"]').value) || BRIDGE.editRole || "impl";
    if(BRIDGE.editTask){
      BRIDGE.editDraft = {taskId: BRIDGE.editTask, role: roleNow, agent: el.value, model: nextMd, effort: nextEf};
    }
    if(ed && cap){
      var mSel = ed.querySelector('[data-tov="model"]');
      var eSel = ed.querySelector('[data-tov="effort"]');
      var dBox = ed.querySelector(".tov-diag");
      if(mSel){
        var mListHtml = (cap.models || []).map(function(m){
          return '<option value="' + esc(m.id) + '"' + (m.id === nextMd ? " selected" : "") + ">" + esc(m.label || m.id) + "</option>";
        }).join("");
        mSel.innerHTML = mListHtml || '<option value="">(无可用模型)</option>';
        if(nextMd) mSel.value = nextMd;
      }
      if(eSel) syncEffortSelectDom(eSel, cap, nextMd, "");
      if(dBox) dBox.innerHTML = renderAgentDiagnosticHtml(cap);
    }
    return;
  }
  if(el.dataset && el.dataset.tov === "model"){
    var edM = el.closest(".route-editor");
    var agValM = (edM && edM.querySelector && edM.querySelector('[data-tov="agent"]') && edM.querySelector('[data-tov="agent"]').value) || (BRIDGE.editDraft && BRIDGE.editDraft.agent) || "";
    var roleValM = (edM && edM.querySelector && edM.querySelector('[data-tov="role"]') && edM.querySelector('[data-tov="role"]').value) || (BRIDGE.editDraft && BRIDGE.editDraft.role) || BRIDGE.editRole || "impl";
    var capM = bridgeAgentCap(agValM);
    var eSelM = edM && edM.querySelector ? edM.querySelector('[data-tov="effort"]') : null;
    var prevEfM = eSelM ? eSelM.value : ((BRIDGE.editDraft && BRIDGE.editDraft.effort) || "");
    var syncedEfM = eSelM ? syncEffortSelectDom(eSelM, capM, el.value, prevEfM) : resolveEffortForModel(capM, el.value, prevEfM);
    if(BRIDGE.editTask){
      BRIDGE.editDraft = {taskId: BRIDGE.editTask, role: roleValM, agent: agValM, model: el.value, effort: syncedEfM};
    }
    return;
  }
  if(el.dataset && el.dataset.tov === "effort"){
    var edE = el.closest && el.closest(".route-editor");
    var agValE = (edE && edE.querySelector && edE.querySelector('[data-tov="agent"]') && edE.querySelector('[data-tov="agent"]').value) || (BRIDGE.editDraft && BRIDGE.editDraft.agent) || "";
    var mdValE = (edE && edE.querySelector && edE.querySelector('[data-tov="model"]') && edE.querySelector('[data-tov="model"]').value) || (BRIDGE.editDraft && BRIDGE.editDraft.model) || "";
    var roleValE = (edE && edE.querySelector && edE.querySelector('[data-tov="role"]') && edE.querySelector('[data-tov="role"]').value) || (BRIDGE.editDraft && BRIDGE.editDraft.role) || BRIDGE.editRole || "impl";
    if(BRIDGE.editTask){
      BRIDGE.editDraft = {taskId: BRIDGE.editTask, role: roleValE, agent: agValE, model: mdValE, effort: el.value};
    }
    return;
  }
  function releaseSelectFocusAfterChange(elNode){
    if(elNode && elNode.tagName === "SELECT" && typeof elNode.blur === "function"){
      try { elNode.blur(); } catch(e){}
    }
    if(BRIDGE.pendingRedraw && !shouldDeferSseRedraw()){
      BRIDGE.pendingRedraw = false;
      refreshHand();
    }
  }
  if(el.dataset && el.dataset.bcfield){
    var bcf = el.dataset.bcfield;
    if(bcf === "reviewIngest"){
      postBridgeConfig({reviewIngest: el.value === "off" ? "off" : "on"});
    } else {
      if(bcf === "rootDir") BRIDGE.bcRootDraft = null;
      var bcPatch = {};
      bcPatch[bcf] = bcf === "rootDir" ? String(el.value || "").trim() : el.value;
      postBridgeConfig({buildCache: bcPatch});
    }
    refreshHand();
    releaseSelectFocusAfterChange(el);
    return;
  }
  if(el.dataset && el.dataset.brole){
    var role = el.dataset.brole, field = el.dataset.bfield;
    var fbRole = role === "fallbackReview";
    var cur = Object.assign({agent:"", model:"", effort:"high"}, (fbRole ? BRIDGE.config.fallbackReviewRoute : (BRIDGE.config.roleRoutes || {})[role]) || {});
    if(field === "agent"){
      var ncap = bridgeAgentCap(el.value);
      cur.agent = el.value;
      cur.model = (ncap && ncap.defaultModel) || ((ncap && ncap.models && ncap.models[0]) ? ncap.models[0].id : "");
      cur.effort = resolveEffortForModel(ncap, cur.model, "");
    } else if(field === "model"){
      var mcap = bridgeAgentCap(cur.agent);
      cur.model = el.value;
      cur.effort = resolveEffortForModel(mcap, cur.model, cur.effort);
    } else {
      cur[field] = el.value;
    }
    var patch = fbRole ? {fallbackReviewRoute: cur} : {roleRoutes: {}};
    if(!fbRole) patch.roleRoutes[role] = cur;
    postBridgeConfig(patch);
    refreshHand();
    releaseSelectFocusAfterChange(el);
    return;
  }
  if(el.dataset && el.dataset.bfield){
    var bf = el.dataset.bfield, p = {};
    if(BRIDGE.autopilot && BRIDGE.autopilot.active && (bf === "preset" || bf === "autoReview" || bf === "autoMerge" || bf === "pauseOnBatchComplete")){
      refreshHand();
      bridgeToast("自动推进运行期间已锁定推进预设与围栏开关，请先暂停推进后再调整", false);
      return;
    }
    if(bf === "preset"){
      var prevPreset = (BRIDGE.config && BRIDGE.config.preset) || "semi_merge";
      if(isFullAutoPreset(el.value) && el.value !== prevPreset){
        var targetPreset = el.value;
        el.value = prevPreset;
        openGuardrailModal("preset", {preset: targetPreset, prevPreset: prevPreset});
        return;
      }
      p.preset = el.value;
      if(el.value === "manual"){
        BRIDGE.config.autoReview = false;
        BRIDGE.config.autoMerge = false;
        BRIDGE.config.autoWrapup = "off";
        BRIDGE.config.autoContinue = false;
        BRIDGE.config.pauseOnBatchComplete = false;
      } else if(el.value === "semi_merge"){
        BRIDGE.config.autoReview = true;
        BRIDGE.config.autoMerge = false;
        BRIDGE.config.autoWrapup = "off";
        BRIDGE.config.autoContinue = false;
        BRIDGE.config.pauseOnBatchComplete = false;
      } else if(el.value === "semi_wrapup"){
        BRIDGE.config.autoReview = true;
        BRIDGE.config.autoMerge = true;
        BRIDGE.config.autoWrapup = "prepare";
        BRIDGE.config.autoContinue = false;
        BRIDGE.config.pauseOnBatchComplete = true;
      } else if(el.value === "auto_batch"){
        BRIDGE.config.autoReview = true;
        BRIDGE.config.autoMerge = true;
        BRIDGE.config.autoWrapup = "run";
        BRIDGE.config.autoContinue = false;
        BRIDGE.config.pauseOnBatchComplete = true;
      } else if(el.value === "auto_pipeline"){
        BRIDGE.config.autoReview = true;
        BRIDGE.config.autoMerge = true;
        BRIDGE.config.autoWrapup = "run";
        BRIDGE.config.autoContinue = true;
        BRIDGE.config.pauseOnBatchComplete = false;
      }
    } else if(bf === "maxConcurrency"){
      p.maxConcurrency = Number(el.value);
      if(typeof setLaneCount === "function") setLaneCount(Number(el.value));
    } else if(bf === "scheduleMode"){
      p.scheduleMode = el.value;
      if(typeof setSchedMode === "function") setSchedMode(el.value);
    } else if(bf === "maxReworkRounds"){
      p.maxReworkRounds = Number(el.value);
    } else if(bf === "autoReview" || bf === "autoMerge" || bf === "pauseOnBatchComplete"){
      p[bf] = !!el.checked;
    }
    postBridgeConfig(p);
    refreshHand();
    releaseSelectFocusAfterChange(el);
  }
}

function bridgeInput(ev){
  if(!isBridgeOnline()) return;
  var el = ev && ev.target;
  if(!el || !el.dataset) return;
  if(el.dataset.bcfield === "rootDir"){
    BRIDGE.bcRootDraft = String(el.value == null ? "" : el.value);
    return;
  }
  if(el.dataset.gfield && BRIDGE.guardrailModal){
    BRIDGE.guardrailModal[el.dataset.gfield] = el.value;
  }
}

function flushDeferredFocusRedraw(){
  BRIDGE.focusOutTimer = null;
  if(BRIDGE.pendingRedraw && !shouldDeferSseRedraw()){
    BRIDGE.pendingRedraw = false;
    refreshHand();
  }
}

function bridgeInit(){
  if(typeof location === "undefined" || !/^https?:$/i.test(location.protocol) || typeof fetch !== "function") return;
  if(typeof document !== "undefined"){
    document.addEventListener("input", bridgeInput);
    document.addEventListener("change", bridgeChange);
    document.addEventListener("scroll", function(ev){
      var t = ev && ev.target;
      if(t && t.id && String(t.id).indexOf("rlog-") === 0){
        var rid = String(t.id).slice(5);
        var st = BRIDGE.openLogs && BRIDGE.openLogs[rid];
        if(st && st.open){
          st.pinnedBottom = isRunLogAtBottom(t);
          st.scrollTop = Number(t.scrollTop) || 0;
        }
      }
    }, true);
    document.addEventListener("focusout", function(){
      if(!BRIDGE.pendingRedraw) return;
      if(BRIDGE.focusOutTimer && typeof clearTimeout === "function"){
        try { clearTimeout(BRIDGE.focusOutTimer); } catch(e){}
        BRIDGE.focusOutTimer = null;
      }
      if(typeof setTimeout === "function"){
        BRIDGE.focusOutTimer = setTimeout(flushDeferredFocusRedraw, 120);
      } else {
        flushDeferredFocusRedraw();
      }
    });
  }
  bridgeFetch("/api/bootstrap", "GET", null, function(err, data){
    if(err || !data || !data.csrfToken) return;
    BRIDGE.connected = true;
    BRIDGE.csrf = data.csrfToken;
    BRIDGE.config = data.config;
    BRIDGE.discovery = data.discovery;
    BRIDGE.autopilot = data.autopilot;
    BRIDGE.runs = data.runs || [];
    syncLocalSchedulePrefsFromConfig(data.config);
    var rawLocalPg = {};
    if(typeof PG !== "undefined" && PG){
      Object.keys(PG).forEach(function(k){
        if(PG[k] === "doing" || PG[k] === "review") rawLocalPg[k] = PG[k];
      });
    }
    if(data.snapshot) applyBridgeSnapshot(data.snapshot);
    var serverMi = (data.snapshot && data.snapshot.manualIntents) || {};
    var isFirstOnlineImport = (BRIDGE.runs || []).length === 0 && Object.keys(serverMi).length === 0;
    if(isFirstOnlineImport){
      var toMergePg = {};
      Object.keys(rawLocalPg).forEach(function(k){
        if(!fileLanded(k) && !Object.prototype.hasOwnProperty.call(serverMi, k)){
          PG[k] = rawLocalPg[k];
          toMergePg[k] = rawLocalPg[k];
        }
      });
      if(Object.keys(toMergePg).length){
        syncIntentToBridge(toMergePg, false);
      }
    }
    refreshHand();

    if(typeof EventSource === "function"){
      var es = new EventSource("/api/events");
      BRIDGE.es = es;
      var hadInitialOpen = false;
      es.onopen = function(){
        var needResync = hadInitialOpen || !BRIDGE.connected;
        hadInitialOpen = true;
        BRIDGE.connected = true;
        if(!needResync) return;
        bridgeFetch("/api/state", "GET", null, function(sErr, stData){
          if(sErr || !stData) return;
          if(stData.config){
            BRIDGE.config = stData.config;
            syncLocalSchedulePrefsFromConfig(stData.config);
          }
          if(stData.discovery) BRIDGE.discovery = stData.discovery;
          if(stData.autopilot) BRIDGE.autopilot = stData.autopilot;
          if(Array.isArray(stData.runs)) BRIDGE.runs = stData.runs;
          if(stData.roomLatest !== undefined) BRIDGE.roomLatest = stData.roomLatest;
          if(stData.snapshot) applyBridgeSnapshot(stData.snapshot);
          flushOrDeferSseRedraw();
          pollOpenLogs();
        });
      };
      es.onerror = function(){
        if(BRIDGE.closing || BRIDGE.shutdown) return;
        if(BRIDGE.connected){
          BRIDGE.connected = false;
          flushOrDeferSseRedraw();
        }
      };
      es.onmessage = function(ev){
        try {
          var msg = JSON.parse(ev.data);
          if(msg.type === "run_log"){
            var ld = msg.data || {};
            if(ld.runId && ld.text){
              appendRunLogChunk(ld.runId, ld.text, ld.nextOffset);
            }
          }
          else if(msg.type === "run_updated"){
            var prevRun = upsertBridgeRun(msg.data);
            if(!tryPatchRunStripInPlace(prevRun, msg.data)){
              flushOrDeferSseRedraw();
            }
            pollOpenLogs();
          }
          else if(msg.type === "runtime_updated"){
            applyBridgeSnapshot(msg.data);
            flushOrDeferSseRedraw();
          }
          else if(msg.type === "autopilot_updated"){
            BRIDGE.autopilot = msg.data;
            flushOrDeferSseRedraw();
          }
          else if(msg.type === "config_updated"){
            if(!BRIDGE.cfgInflight){
              BRIDGE.config = msg.data;
              syncLocalSchedulePrefsFromConfig(msg.data);
              flushOrDeferSseRedraw();
            }
          }
          else if(msg.type === "discovery_updated"){
            BRIDGE.discovery = msg.data;
            flushOrDeferSseRedraw();
          }
          else if(msg.type === "room_updated"){
            BRIDGE.roomLatest = msg.data;
            flushOrDeferSseRedraw();
          }
        } catch(e){}
      };
    }
    if(!BRIDGE.logTimer && typeof setInterval === "function"){
      BRIDGE.logTimer = setInterval(pollOpenLogs, 1500);
    }
  });
}
