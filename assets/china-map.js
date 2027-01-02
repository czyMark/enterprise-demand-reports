(function () {
  var root = document.querySelector("[data-china-map]");
  if (!root || !window.echarts) return;

  var geoUrl = root.getAttribute("data-geo") || "";
  var counts = {};
  var countsNode = document.getElementById("region-counts");
  try {
    counts = JSON.parse((countsNode && countsNode.textContent) || "{}");
  } catch (err) {
    counts = {};
  }

  function toMapName(region) {
    if (region === "北京") return "北京市";
    if (region === "上海") return "上海市";
    if (region === "天津") return "天津市";
    if (region === "重庆") return "重庆市";
    return region || "";
  }

  function fromMapName(name, mapNames) {
    var keys = Object.keys(counts);
    for (var i = 0; i < keys.length; i += 1) {
      if (toMapName(keys[i]) === name) return keys[i];
    }
    if (name === "北京市" && Object.prototype.hasOwnProperty.call(counts, "北京")) return "北京";
    return mapNames[name] ? name : "";
  }

  var chartEl = root.querySelector(".china-map");
  var statusEl = root.querySelector("[data-map-status]");
  if (!chartEl) return;
  var chart = echarts.init(chartEl);
  var mapNames = {};

  function setStatus(selected) {
    if (!statusEl) return;
    if (!selected || selected === "all") {
      var total = 0;
      Object.keys(counts).forEach(function (key) {
        total += Number(counts[key] || 0);
      });
      statusEl.textContent = "当前：全部 " + total;
      return;
    }
    statusEl.textContent = "当前：" + selected + " " + (counts[selected] || 0);
  }

  window.paintChinaMap = function (selected) {
    setStatus(selected);
    root.querySelectorAll("button.pick").forEach(function (node) {
      node.classList.toggle("on", node.dataset.value === selected);
    });
    if (!chart) return;
    chart.dispatchAction({ type: "unselect", seriesIndex: 0 });
    if (selected && selected !== "all") {
      var mapName = toMapName(selected);
      if (mapNames[mapName]) {
        chart.dispatchAction({ type: "select", seriesIndex: 0, name: mapName });
      }
    }
  };

  function choose(region) {
    if (!region) return;
    if (window.selectDemandRegion) window.selectDemandRegion(region);
    else window.paintChinaMap(region);
  }

  root.addEventListener("click", function (event) {
    var zoom = event.target.closest("[data-map-zoom]");
    if (zoom && chart) {
      var option = chart.getOption();
      var current = (option.series && option.series[0] && option.series[0].zoom) || 1;
      var next = zoom.getAttribute("data-map-zoom") === "in" ? current * 1.35 : current / 1.35;
      next = Math.max(0.8, Math.min(8, next));
      chart.setOption({ series: [{ zoom: next }] });
      return;
    }
    var button = event.target.closest("button.pick");
    if (!button) return;
    choose(button.dataset.value || "all");
  });

  fetch(geoUrl)
    .then(function (response) {
      return response.json();
    })
    .then(function (geo) {
      echarts.registerMap("china", geo);
      (geo.features || []).forEach(function (feature) {
        var name = feature.properties && feature.properties.name;
        if (name) mapNames[name] = true;
      });
      var data = [];
      var max = 0;
      Object.keys(counts).forEach(function (region) {
        var name = toMapName(region);
        if (!mapNames[name]) return;
        var value = Number(counts[region] || 0);
        if (value > max) max = value;
        data.push({ name: name, value: value });
      });
      chart.setOption({
        tooltip: {
          trigger: "item",
          formatter: function (params) {
            var value = params.value;
            if (value == null || value === "-" || isNaN(value)) value = 0;
            return (params.name || "南海诸岛") + "：" + value;
          },
        },
        visualMap: {
          min: 0,
          max: max || 1,
          left: 8,
          bottom: 8,
          text: ["多", "少"],
          calculable: true,
          inRange: { color: ["#f3efe8", "#9ec5cb", "#1f6a78", "#c45c26"] },
        },
        series: [
          {
            type: "map",
            map: "china",
            roam: true,
            scaleLimit: { min: 0.8, max: 8 },
            zoom: 1.15,
            layoutCenter: ["50%", "52%"],
            layoutSize: "118%",
            selectedMode: "single",
            data: data,
            nameProperty: "name",
            label: { show: true, fontSize: 12, color: "#1b2430" },
            itemStyle: { borderColor: "#fffdf9", borderWidth: 1, areaColor: "#f3efe8" },
            emphasis: { label: { show: true }, itemStyle: { areaColor: "#7fb3bc" } },
            select: { itemStyle: { areaColor: "#c45c26" }, label: { color: "#ffffff" } },
          },
        ],
      });
      chart.on("click", function (params) {
        if (!params || !params.name) return;
        var region = fromMapName(params.name, mapNames);
        if (!region || !Object.prototype.hasOwnProperty.call(counts, region)) return;
        choose(region);
      });
      var initial = "all";
      try {
        var queryRegion = new URLSearchParams(window.location.search).get("region");
        if (queryRegion) initial = queryRegion;
      } catch (err) {}
      if (window.selectDemandRegion) window.selectDemandRegion(initial);
      else window.paintChinaMap(initial);
      window.addEventListener("resize", function () {
        chart.resize();
      });
    })
    .catch(function () {
      if (statusEl) statusEl.textContent = "地图没有加载出来。";
    });
})();
