(function () {
  var main = document.querySelector("main[data-page]");
  if (!main) return;

  var PAGE_SIZE = 40;
  var page = main.getAttribute("data-page") || "";
  var selected = "all";
  var weekData = null;
  var prevData = null;
  var vocab = { noise: [], tags: [] };
  var listState = { items: [], shown: 0, box: null, body: null, sentinel: null };

  function esc(value) {
    return String(value || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fetchJson(url) {
    return fetch(url, { cache: "no-store" }).then(function (response) {
      if (!response.ok) throw new Error(url);
      return response.json();
    });
  }

  function articleText(item) {
    return String(item.title || "");
  }

  function cleanTitle(title) {
    var text = String(title || "");
    (vocab.noise || []).forEach(function (noise) {
      text = text.split(noise).join("");
    });
    text = text.replace(/20\d{2}年度?/g, "");
    text = text.replace(/[（(【\[][^）)】\]]{0,24}[）)】\]]/g, "");
    text = text.replace(/(招标公告|采购公告|公开招标|公告|项目)$/g, "");
    return text.replace(/\s+/g, "").replace(/^[\s\-_\/]+|[\s\-_\/]+$/g, "");
  }

  function extractTags(item) {
    var text = articleText(item);
    (vocab.noise || []).forEach(function (noise) {
      text = text.split(noise).join(" ");
    });
    var found = [];
    var tags = vocab.tags || [];
    for (var t = 0; t < tags.length; t += 1) {
      var tag = tags[t] || {};
      var name = tag.name || "";
      if (!name) continue;
      var unless = tag.unless || [];
      var skip = false;
      for (var i = 0; i < unless.length; i += 1) {
        if (text.indexOf(unless[i]) >= 0) {
          skip = true;
          break;
        }
      }
      if (skip) continue;
      if (text.indexOf("食堂") >= 0 && name.indexOf("餐饮") >= 0) continue;
      var words = tag.match || [];
      for (var j = 0; j < words.length; j += 1) {
        if (text.indexOf(words[j]) >= 0) {
          found.push(name);
          break;
        }
      }
    }
    if (found.length) return found;
    var phrase = cleanTitle(item.title || "");
    if (phrase.length >= 4) return [phrase.slice(0, 24)];
    return found;
  }

  function applyTags(items) {
    (items || []).forEach(function (item) {
      item.tags = extractTags(item);
    });
    return items || [];
  }

  function vocabNames() {
    var names = {};
    (vocab.tags || []).forEach(function (tag) {
      if (tag && tag.name) names[tag.name] = true;
    });
    return names;
  }

  function tagCounts(items) {
    var counts = {};
    var allowed = vocabNames();
    items.forEach(function (item) {
      (item.tags || []).forEach(function (tag) {
        if (!allowed[tag]) return;
        counts[tag] = (counts[tag] || 0) + 1;
      });
    });
    return Object.keys(counts)
      .map(function (name) {
        return [name, counts[name]];
      })
      .sort(function (a, b) {
        return b[1] - a[1] || a[0].localeCompare(b[0], "zh");
      });
  }

  function regionCounts(items) {
    var counts = {};
    items.forEach(function (item) {
      var name = item.region || "未写地区";
      counts[name] = (counts[name] || 0) + 1;
    });
    return counts;
  }

  function pct(count, total) {
    if (!total) return "0%";
    return ((count / total) * 100).toFixed(1) + "%";
  }

  function workText(item) {
    var text = item.detail || item.summary || "公告没有写出具体采购或工作内容。";
    if (text.length > 420) text = text.slice(0, 420).replace(/\s+$/, "") + "……";
    return text;
  }

  function tagHtml(tags) {
    if (!tags || !tags.length) return "—";
    return (
      '<div class="item-tags">' +
      tags
        .map(function (tag) {
          return "<span>" + esc(tag) + "</span>";
        })
        .join("") +
      "</div>"
    );
  }

  function isProvince(name) {
    if (name === "北京" || name === "上海" || name === "天津" || name === "重庆") return true;
    return /省$|市$|自治区$|特别行政区$/.test(name || "");
  }

  function mapBlock(items) {
    var counts = regionCounts(items);
    var extras = Object.keys(counts)
      .filter(function (name) {
        return name && !isProvince(name);
      })
      .sort(function (a, b) {
        return counts[b] - counts[a];
      });
    var buttons =
      '<button type="button" class="pick on" data-value="all"><b>' +
      items.length +
      "</b><span>全部</span></button>";
    extras.forEach(function (name) {
      buttons +=
        '<button type="button" class="pick" data-value="' +
        esc(name) +
        '"><b>' +
        counts[name] +
        "</b><span>" +
        esc(name) +
        "</span></button>";
    });
    return (
      '<div class="china-map-block region-tags" data-filters data-china-map data-map-mode="filter" data-geo="' +
      esc(main.getAttribute("data-geo") || "") +
      '">' +
      '<div class="china-map" role="img" aria-label="中国地图，颜色表示各地区需求个数"></div>' +
      '<div class="region-picks">' +
      buttons +
      "</div>" +
      '<p class="map-status" data-map-status>当前：全部 ' +
      items.length +
      "</p>" +
      '<script type="application/json" id="region-counts">' +
      JSON.stringify(counts) +
      "</script>" +
      "</div>"
    );
  }

  function cloudColor(ratio) {
    var dark = [18, 58, 70];
    var light = [132, 164, 170];
    var rgb = dark.map(function (value, index) {
      return Math.round(light[index] + (value - light[index]) * ratio);
    });
    return "rgb(" + rgb.join(",") + ")";
  }

  function barsHtml(items) {
    var rows = tagCounts(items);
    if (!rows.length) return "<p>这一周还没有可统计的标签。</p>";
    var top = rows[0][1] || 1;
    return (
      '<div class="cloud" style="position:relative;display:block;min-height:520px;overflow:hidden">' +
      rows
        .map(function (row) {
          var ratio = Math.pow(row[1] / top, 0.62);
          var size = Math.round(13 + ratio * 43);
          return (
            '<span class="cloud-word" data-size="' +
            size +
            '" title="' +
            row[1] +
            '" style="position:absolute;left:0;top:0;line-height:1;font-weight:700;white-space:nowrap;font-size:' +
            size +
            "px;color:" +
            cloudColor(ratio) +
            '">' +
            esc(row[0]) +
            "</span>"
          );
        })
        .join("") +
      "</div>"
    );
  }

  function overlaps(box, placed, pad) {
    for (var i = 0; i < placed.length; i++) {
      var other = placed[i];
      if (!(box.r + pad < other.l || box.l - pad > other.r || box.b + pad < other.t || box.t - pad > other.b)) {
        return true;
      }
    }
    return false;
  }

  function findSpot(w, h, width, height, placed) {
    var cx = width / 2;
    var cy = height / 2;
    var pad = 8;
    if (w > width - 16 || h > height - 16) return null;
    for (var step = 0; step < 7000; step++) {
      var angle = step * 0.41;
      var radius = step === 0 ? 0 : 5 + step * 0.68;
      var x = cx + Math.cos(angle) * radius * 1.42 - w / 2;
      var y = cy + Math.sin(angle) * radius * 0.9 - h / 2;
      if (x < 8 || y < 8 || x + w > width - 8 || y + h > height - 8) continue;
      var box = { l: x, t: y, r: x + w, b: y + h };
      if (!overlaps(box, placed, pad)) return box;
    }
    return null;
  }

  function layoutCloud(root) {
    var words = Array.prototype.slice.call(root.querySelectorAll(".cloud-word"));
    if (!words.length) return;
    var width = Math.max(280, root.clientWidth);
    var height = Math.max(480, Math.round(width * 0.7));
    root.style.position = "relative";
    root.style.display = "block";
    root.style.visibility = "hidden";
    var scale = width < 760 ? Math.max(0.55, width / 900) : 1;
    words.forEach(function (word) {
      var base = parseFloat(word.getAttribute("data-size") || word.style.fontSize || "16");
      word.style.fontSize = Math.max(12, Math.round(base * scale)) + "px";
    });
    words.sort(function (a, b) {
      return parseFloat(b.style.fontSize || "0") - parseFloat(a.style.fontSize || "0");
    });
    var placed = [];
    var attempt = 0;
    while (attempt < 12) {
      root.style.height = height + "px";
      placed = [];
      var failed = false;
      for (var i = 0; i < words.length; i++) {
        var word = words[i];
        var size = parseFloat(word.style.fontSize || "16");
        word.style.position = "absolute";
        word.style.whiteSpace = "nowrap";
        word.style.lineHeight = "1";
        word.style.left = "0px";
        word.style.top = "0px";
        while (word.offsetWidth > width - 20 && size > 12) {
          size -= 1;
          word.style.fontSize = size + "px";
        }
        var spot = findSpot(word.offsetWidth, word.offsetHeight, width, height, placed);
        if (!spot) {
          failed = true;
          break;
        }
        word.style.left = Math.round(spot.l) + "px";
        word.style.top = Math.round(spot.t) + "px";
        placed.push(spot);
      }
      if (!failed) break;
      height += 80;
      attempt += 1;
    }
    var bottom = 0;
    placed.forEach(function (box) {
      if (box.b > bottom) bottom = box.b;
    });
    if (placed.length < words.length) {
      var cursorX = 8;
      var cursorY = bottom + 16;
      var rowH = 0;
      for (var j = placed.length; j < words.length; j++) {
        var rest = words[j];
        var restW = rest.offsetWidth;
        var restH = rest.offsetHeight;
        if (cursorX > 8 && cursorX + restW > width - 8) {
          cursorX = 8;
          cursorY += rowH + 10;
          rowH = 0;
        }
        rest.style.left = Math.round(cursorX) + "px";
        rest.style.top = Math.round(cursorY) + "px";
        cursorX += restW + 12;
        if (restH > rowH) rowH = restH;
        bottom = cursorY + restH;
      }
    }
    var minTop = Infinity;
    var maxBottom = 0;
    words.forEach(function (word) {
      var top = parseFloat(word.style.top) || 0;
      var wordBottom = top + word.offsetHeight;
      if (top < minTop) minTop = top;
      if (wordBottom > maxBottom) maxBottom = wordBottom;
    });
    if (!isFinite(minTop)) minTop = 0;
    var shiftY = 26 - minTop;
    words.forEach(function (word) {
      word.style.top = Math.round((parseFloat(word.style.top) || 0) + shiftY) + "px";
    });
    root.style.height = Math.ceil(maxBottom + shiftY + 26) + "px";
    root.style.visibility = "visible";
  }

  function layoutClouds() {
    Array.prototype.forEach.call(document.querySelectorAll(".cloud"), layoutCloud);
  }

  function hotHtml(items) {
    var rows = tagCounts(items).slice(0, 3);
    if (!rows.length) return "<p>还没有可统计的标签。</p>";
    return (
      '<div class="rank">' +
      rows
        .map(function (row, index) {
          return (
            "<div><b>" +
            row[1] +
            "</b><span>第" +
            (index + 1) +
            "　" +
            esc(row[0]) +
            "</span><span>" +
            pct(row[1], items.length) +
            "</span></div>"
          );
        })
        .join("") +
      "</div>"
    );
  }

  function heatStatus(prevCount, currCount, prevShare, currShare, prevRank, currRank) {
    if (prevCount && !currCount) return "本周未见";
    if (currCount && !prevCount) return "本周新出现";
    if (prevRank <= 3 && currRank <= 3) {
      if (currShare - prevShare > 0.03) return "继续，占比上升";
      if (prevShare - currShare > 0.03) return "继续，占比下降";
      return "继续";
    }
    if (currShare - prevShare > 0.03) return "占比上升";
    if (prevShare - currShare > 0.03) return "占比下降";
    return "占比接近";
  }

  function continuityHtml(currItems, prevItems) {
    var curr = {};
    var prev = {};
    tagCounts(currItems).forEach(function (row, index) {
      curr[row[0]] = { count: row[1], rank: index + 1 };
    });
    tagCounts(prevItems).forEach(function (row, index) {
      prev[row[0]] = { count: row[1], rank: index + 1 };
    });
    var names = tagCounts(prevItems).map(function (row) {
      return row[0];
    });
    tagCounts(currItems).forEach(function (row) {
      if (names.indexOf(row[0]) < 0) names.push(row[0]);
    });
    var html =
      "<table><tr><th>标签</th><th>上周</th><th>本周</th><th>热度</th></tr>";
    names.forEach(function (name) {
      var prevCount = (prev[name] && prev[name].count) || 0;
      var currCount = (curr[name] && curr[name].count) || 0;
      var status = heatStatus(
        prevCount,
        currCount,
        prevItems.length ? prevCount / prevItems.length : 0,
        currItems.length ? currCount / currItems.length : 0,
        (prev[name] && prev[name].rank) || 99,
        (curr[name] && curr[name].rank) || 99
      );
      html +=
        "<tr><td>" +
        esc(name) +
        "</td><td>" +
        prevCount +
        "　" +
        pct(prevCount, prevItems.length) +
        "</td><td>" +
        currCount +
        "　" +
        pct(currCount, currItems.length) +
        '</td><td><span class="pill">' +
        esc(status) +
        "</span></td></tr>";
    });
    return html + "</table>";
  }

  function heatConclusion(currItems, prevItems, complete) {
    if (!complete) return "上周还没有完整存档。";
    var prevTop = tagCounts(prevItems)
      .slice(0, 3)
      .map(function (row) {
        return row[0];
      });
    var currTop = tagCounts(currItems)
      .slice(0, 3)
      .map(function (row) {
        return row[0];
      });
    if (!prevTop.length || !currTop.length) return "这一周还没有足够的标签可以和上周对比。";
    var kept = prevTop.filter(function (name) {
      return currTop.indexOf(name) >= 0;
    });
    var lead = "";
    if (prevTop[0] === currTop[0]) {
      lead = "上周最热的是「" + prevTop[0] + "」，本周仍是第一，这个标签的热度在继续。";
    } else if (currTop.indexOf(prevTop[0]) >= 0) {
      lead =
        "上周最热的是「" +
        prevTop[0] +
        "」，本周仍在前三，热度还在，但第一已经换成「" +
        currTop[0] +
        "」。";
    } else {
      lead =
        "上周最热的是「" +
        prevTop[0] +
        "」，本周已不在前三，热门标签换成了「" +
        currTop[0] +
        "」。";
    }
    if (kept.length) lead += "上周前三里，本周仍在前三的有：" + kept.join("、") + "。";
    else lead += "上周前三和本周前三没有重合。";
    return lead;
  }

  function dailySummary(dayItems, prevItems) {
    if (!dayItems.length) return "今天没有收到带日期、并且能看到正文的公开需求公告。";
    var tops = tagCounts(dayItems).slice(0, 3);
    var lead = tops
      .map(function (row) {
        return row[0] + " " + row[1] + " 条";
      })
      .join("、");
    var regions = {};
    dayItems.forEach(function (item) {
      var name = item.region || "";
      if (name) regions[name] = (regions[name] || 0) + 1;
    });
    var regionText = Object.keys(regions)
      .sort(function (a, b) {
        return regions[b] - regions[a];
      })
      .slice(0, 3)
      .join("、");
    var text = "今天收到 " + dayItems.length + " 条招标和采购公告。标签比较多的是：" + lead + "。";
    if (regionText) text += "地区上比较多的是：" + regionText + "。";
    if (prevItems.length) {
      var prevTop = tagCounts(prevItems)
        .slice(0, 3)
        .map(function (row) {
          return row[0];
        });
      var currTop = tops.map(function (row) {
        return row[0];
      });
      var kept = prevTop.filter(function (name) {
        return currTop.indexOf(name) >= 0;
      });
      var added = currTop.filter(function (name) {
        return prevTop.indexOf(name) < 0;
      });
      if (kept.length) text += "和上一天相比，仍在前排的标签有：" + kept.join("、") + "。";
      if (added.length) text += "今天新进入前排的标签有：" + added.join("、") + "。";
    }
    return text;
  }

  function rowHtml(item) {
    return (
      '<tr class="entry" data-region="' +
      esc(item.region || "") +
      '"><td><a href="' +
      esc(item.url || "#") +
      '" target="_blank" rel="noreferrer">' +
      esc(item.title || "") +
      '</a><p class="work">' +
      esc(workText(item)) +
      "</p></td><td>" +
      esc(item.region || "") +
      "</td><td>" +
      tagHtml(item.tags) +
      "</td><td>" +
      esc(item.published_at || "") +
      "</td></tr>"
    );
  }

  function cardHtml(item) {
    var meta = [item.region, item.business, (item.tags || []).join("、"), "发布 " + (item.published_at || "")]
      .filter(Boolean)
      .join("　");
    return (
      '<a class="card entry" data-region="' +
      esc(item.region || "") +
      '" href="' +
      esc(item.url || "#") +
      '" target="_blank" rel="noreferrer"><h3>' +
      esc(item.title || "") +
      '</h3><p class="meta">' +
      esc(meta) +
      '</p><p class="label">采购或工作内容</p><p>' +
      esc(workText(item)) +
      '</p><span class="go">打开原公告</span></a>'
    );
  }

  function filteredItems(items) {
    if (selected === "all") return items;
    return items.filter(function (item) {
      return (item.region || "") === selected;
    });
  }

  function renderMore() {
    if (!listState.body) return;
    var next = listState.items.slice(listState.shown, listState.shown + PAGE_SIZE);
    if (!next.length) return;
    listState.body.insertAdjacentHTML("beforeend", next.map(rowHtml).join(""));
    listState.shown += next.length;
  }

  function fillVisible() {
    renderMore();
    if (!listState.sentinel || listState.shown >= listState.items.length) return;
    var rect = listState.sentinel.getBoundingClientRect();
    if (rect.top < window.innerHeight + 120) fillVisible();
  }

  function resetList(items) {
    listState.items = filteredItems(items);
    listState.shown = 0;
    if (listState.body) listState.body.innerHTML = "";
    fillVisible();
    var empty = listState.box && listState.box.querySelector(".empty-filter");
    if (!listState.items.length) {
      if (!empty && listState.box) {
        empty = document.createElement("p");
        empty.className = "note empty-filter";
        empty.textContent = "这个条件下没有条目。";
        listState.box.appendChild(empty);
      }
      if (empty) empty.hidden = false;
    } else if (empty) {
      empty.hidden = true;
    }
  }

  function bindLazy() {
    if (!listState.sentinel || !window.IntersectionObserver) {
      while (listState.shown < listState.items.length) renderMore();
      return;
    }
    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) fillVisible();
      });
    });
    observer.observe(listState.sentinel);
  }

  function bindFilters(items) {
    window.selectDemandRegion = function (value) {
      selected = value || "all";
      if (window.paintChinaMap) window.paintChinaMap(selected);
      if (listState.body) resetList(items);
      document.querySelectorAll("a.card.entry").forEach(function (node) {
        node.hidden = selected !== "all" && node.getAttribute("data-region") !== selected;
      });
    };
  }

  function loadMap() {
    var assets = main.getAttribute("data-assets") || "assets/";
    var first = document.createElement("script");
    first.src = assets + "echarts.min.js";
    first.onload = function () {
      var second = document.createElement("script");
      second.src = assets + "china-map.js";
      document.body.appendChild(second);
    };
    document.body.appendChild(first);
  }

  function bindFullscreen() {
    var full = document.querySelector("[data-fullscreen]");
    if (!full) return;
    full.addEventListener("click", function () {
      var node = document.documentElement;
      if (!document.fullscreenElement) {
        if (node.requestFullscreen) node.requestFullscreen();
      } else if (document.exitFullscreen) {
        document.exitFullscreen();
      }
    });
  }

  function fail() {
    main.innerHTML = "<section><p>数据没有加载出来。</p></section>";
  }

  function renderHome(index) {
    var weeks = index.weeks || [];
    var latest = weeks[0] || {};
    var rows = weeks
      .map(function (week) {
        return (
          "<tr><td><a href=\"" +
          esc(week.href) +
          '">' +
          week.year +
          "年第" +
          week.week +
          "周</a></td><td>" +
          esc(week.start) +
          " 至 " +
          esc(week.end) +
          "</td><td>" +
          week.count +
          "</td><td>" +
          esc(week.status) +
          "</td></tr>"
        );
      })
      .join("");
    main.innerHTML =
      "<section><p class=\"kicker\">本周</p><h2>" +
      (latest.year || "") +
      "年第" +
      (latest.week || "") +
      "周</h2><div class=\"board-actions\">" +
      '<a class="primary" href="' +
      esc(index.latest_board || latest.href || "#") +
      '">打开本周看板</a>' +
      '<a class="primary" href="' +
      esc(index.latest_daily || "#") +
      '">今日日报 ' +
      esc(index.today || "") +
      "</a></div></section>" +
      '<section><h2>历史看板</h2><table class="history"><tr><th>年周</th><th>日期</th><th>需求条数</th><th>状态</th></tr>' +
      rows +
      "</table></section>";
  }

  function weekComment(items, prevItems, complete) {
    if (!items.length) return "本周还没有可统计的招标和采购公告。";
    var tops = tagCounts(items).slice(0, 3);
    var text = "本周收到 " + items.length + " 条招标和采购公告。";
    if (tops.length) {
      text +=
        "出现较多的是" +
        tops
          .map(function (row) {
            return row[0] + " " + row[1];
          })
          .join("、") +
        "。";
    }
    return text + heatConclusion(items, prevItems, complete);
  }

  function renderBoard() {
    var items = weekData.items || [];
    var complete = !!(prevData && prevData.items && prevData.items.length && prevData.end < weekData.start);
    var prevItems = complete ? prevData.items : [];
    var construction = items.filter(function (item) {
      return (item.business || "").indexOf("工程") >= 0;
    }).length;
    var procurement = items.filter(function (item) {
      return (item.business || "").indexOf("采购") >= 0;
    }).length;
    var finished = main.getAttribute("data-finished") === "true";
    main.innerHTML =
      '<p class="kicker">' +
      (finished ? "本周总结" : "本周进行中") +
      "</p>" +
      '<div class="board-actions"><a class="primary" href="详情.html">看详情</a>' +
      '<button type="button" class="ghost" data-fullscreen>全屏看板</button></div>' +
      '<div class="kpis"><div><b>' +
      items.length +
      "</b><span>本周已采集</span></div><div><b>" +
      construction +
      "</b><span>工程建设</span></div><div><b>" +
      procurement +
      "</b><span>政府采购</span></div><div><b>" +
      (complete ? prevItems.length : "-") +
      "</b><span>上周</span></div></div>" +
      "<section><h2>本周评语</h2><p>" +
      esc(weekComment(items, prevItems, complete)) +
      "</p></section>" +
      "<section><h2>数据云图</h2>" +
      barsHtml(items) +
      "</section>" +
      "<section><h2>标签对照</h2>" +
      (complete ? continuityHtml(items, prevItems) : '<p class="note">上周还没有完整存档。</p>') +
      "</section>" +
      "<section><h2>各地区需求个数</h2>" +
      mapBlock(items) +
      "</section>";
    bindFullscreen();
    bindFilters(items);
    layoutClouds();
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(layoutClouds);
    loadMap();
  }

  function renderDetail() {
    var items = weekData.items || [];
    main.innerHTML =
      "<section><p class=\"kicker\">" +
      weekData.year +
      "年第" +
      weekData.week +
      "周</p>" +
      mapBlock(items) +
      "</section>" +
      '<section data-list><h2>本周条目</h2><table><thead><tr><th>标题与采购或工作内容</th><th>地区</th><th>标签</th><th>日期</th></tr></thead><tbody></tbody></table><div class="lazy-sentinel"></div></section>';
    listState.box = main.querySelector("[data-list]");
    listState.body = main.querySelector("tbody");
    listState.sentinel = main.querySelector(".lazy-sentinel");
    bindFilters(items);
    resetList(items);
    bindLazy();
    loadMap();
  }

  function renderDaily() {
    var day = main.getAttribute("data-date") || "";
    var items = (weekData.items || []).filter(function (item) {
      return item.published_at === day;
    });
    var parts = day.split("-");
    var prevDate = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
    prevDate.setDate(prevDate.getDate() - 1);
    var prevMonth = prevDate.getMonth() + 1;
    var prevDayNum = prevDate.getDate();
    var prevDay =
      prevDate.getFullYear() +
      "-" +
      (prevMonth < 10 ? "0" : "") +
      prevMonth +
      "-" +
      (prevDayNum < 10 ? "0" : "") +
      prevDayNum;
    var prev = (weekData.items || []).filter(function (item) {
      return item.published_at === prevDay;
    });
    var featured = items.slice().sort(function (a, b) {
      return String(b.published_at || "").localeCompare(String(a.published_at || ""));
    }).slice(0, 12);
    main.innerHTML =
      "<section><p class=\"kicker\">" +
      weekData.year +
      "年第" +
      weekData.week +
      "周 · " +
      Number(parts[1]) +
      "月" +
      Number(parts[2]) +
      "日</p><h2>今日总结</h2><p>" +
      esc(dailySummary(items, prev)) +
      "</p>" +
      mapBlock(items) +
      "</section>" +
      "<section data-list><h2>今日值得看的需求</h2>" +
      (featured.length ? featured.map(cardHtml).join("") : "<p>今天没有可单列的需求。</p>") +
      "</section>" +
      '<section data-list><h2>今日全部条目</h2><table><thead><tr><th>标题与采购或工作内容</th><th>地区</th><th>标签</th><th>日期</th></tr></thead><tbody></tbody></table><div class="lazy-sentinel"></div></section>';
    listState.box = main.querySelectorAll("[data-list]")[1];
    listState.body = main.querySelector("tbody");
    listState.sentinel = main.querySelector(".lazy-sentinel");
    bindFilters(items);
    resetList(items);
    bindLazy();
    loadMap();
  }

  function loadWeekPages() {
    var weekUrl = main.getAttribute("data-week");
    var tagsUrl = main.getAttribute("data-tags");
    var prevUrl = main.getAttribute("data-prev");
    Promise.all([
      fetchJson(weekUrl),
      fetchJson(tagsUrl).catch(function () {
        return { noise: [], tags: [] };
      }),
      prevUrl ? fetchJson(prevUrl).catch(function () { return null; }) : Promise.resolve(null),
    ])
      .then(function (result) {
        weekData = result[0];
        vocab = result[1] || vocab;
        prevData = result[2];
        applyTags(weekData.items || []);
        if (prevData) applyTags(prevData.items || []);
        if (page === "board") renderBoard();
        else if (page === "detail") renderDetail();
        else if (page === "daily") renderDaily();
      })
      .catch(fail);
  }

  var cloudTimer = 0;
  window.addEventListener("resize", function () {
    clearTimeout(cloudTimer);
    cloudTimer = setTimeout(layoutClouds, 120);
  });
  document.addEventListener("fullscreenchange", function () {
    setTimeout(layoutClouds, 60);
  });

  if (page === "home") {
    fetchJson(main.getAttribute("data-index")).then(renderHome).catch(fail);
    return;
  }
  loadWeekPages();
})();
