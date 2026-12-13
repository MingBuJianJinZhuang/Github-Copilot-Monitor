(function () {
    const SVG = "http://www.w3.org/2000/svg";
    const COLORS = ["#17624f", "#3b9674", "#80b99d", "#d09b48", "#7188b7", "#b47a9b", "#8b9a62", "#9b806e"];
    const number = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 });
    const compact = new Intl.NumberFormat("zh-CN", { notation: "compact", maximumSignificantDigits: 3 });

    function svgNode(tag, attrs, content) {
        const el = document.createElementNS(SVG, tag);
        Object.entries(attrs).forEach(([key, value]) => el.setAttribute(key, value));
        if (content !== undefined) el.textContent = content;
        return el;
    }
    function htmlNode(tag, content, className) {
        const el = document.createElement(tag);
        if (className) el.className = className;
        if (content !== undefined) el.textContent = content;
        return el;
    }
    function cleanModels(models) {
        return [...(models || [])]
            .filter(m => Number.isFinite(Number(m.billed_credits)) && Number(m.billed_credits) >= 0)
            .sort((a, b) => Number(b.billed_credits) - Number(a.billed_credits));
    }

    window.renderModelCharts = function (barContainer, pieContainer, models) {
        barContainer.replaceChildren();
        pieContainer.replaceChildren();
        const sorted = cleanModels(models);
        const total = sorted.reduce((sum, m) => sum + Number(m.billed_credits), 0);
        if (!sorted.length || total <= 0) {
            barContainer.append(htmlNode("p", "暂无可绘制的模型用量。", "muted"));
            pieContainer.append(htmlNode("p", "暂无可绘制的模型占比。", "muted"));
            return;
        }
        const bars = htmlNode("ol", "", "model-bars");
        sorted.forEach((model, index) => {
            const value = Number(model.billed_credits), share = value / total * 100;
            const item = htmlNode("li", "", "model-bar-item");
            const header = htmlNode("div", "", "model-bar-header");
            header.append(htmlNode("span", model.name), htmlNode("strong", number.format(value) + " Credits · " + number.format(share) + "%"));
            const track = htmlNode("div", "", "model-bar-track");
            track.setAttribute("role", "img");
            track.setAttribute("aria-label", model.name + "，" + number.format(share) + "%");
            const fill = htmlNode("span", "", "model-bar-fill");
            fill.style.width = share + "%";
            fill.style.backgroundColor = COLORS[index % COLORS.length];
            track.append(fill);
            item.append(header, track);
            bars.append(item);
        });
        barContainer.append(bars);

        const center = 110, radius = 76, circumference = 2 * Math.PI * radius;
        const svg = svgNode("svg", { class: "model-donut", viewBox: "0 0 220 220", role: "img", "aria-label": "各模型账单用量占比" });
        let offset = 0;
        sorted.forEach((model, index) => {
            const value = Number(model.billed_credits);
            if (value <= 0) return;
            const length = value / total * circumference;
            const circle = svgNode("circle", {
                cx: center, cy: center, r: radius, fill: "none",
                stroke: COLORS[index % COLORS.length], "stroke-width": 30,
                "stroke-dasharray": Math.max(0, length - 1.5) + " " + circumference,
                "stroke-dashoffset": -offset, transform: "rotate(-90 110 110)"
            });
            circle.append(svgNode("title", {}, model.name + ": " + number.format(value) + " Credits"));
            svg.append(circle);
            offset += length;
        });
        svg.append(
            svgNode("text", { x: 110, y: 105, "text-anchor": "middle", class: "donut-total" }, number.format(total)),
            svgNode("text", { x: 110, y: 127, "text-anchor": "middle", class: "donut-caption" }, "总 Credits")
        );
        const legend = htmlNode("ul", "", "model-legend");
        sorted.forEach((model, index) => {
            const value = Number(model.billed_credits);
            const item = htmlNode("li", "", "model-legend-item");
            const label = htmlNode("span", "", "model-legend-label");
            const swatch = htmlNode("i", "", "model-legend-swatch");
            swatch.style.backgroundColor = COLORS[index % COLORS.length];
            label.append(swatch, htmlNode("span", model.name));
            item.append(label, htmlNode("strong", number.format(value / total * 100) + "%"));
            legend.append(item);
        });
        const wrapper = htmlNode("div", "", "model-pie-layout");
        wrapper.append(svg, legend);
        pieContainer.append(wrapper);
    };

    window.renderUsageTrend = function (container, options) {
        const year = options.year, month = options.month, days = options.days;
        const selectedDate = options.selectedDate, onSelect = options.onSelect;
        container.replaceChildren();
        if (!days.length) return;
        const lastDay = new Date(year, month, 0).getDate();
        const width = 360, height = 174, left = 45, right = 340, top = 14, bottom = 144;
        const dayWidth = (right - left) / Math.max(1, lastDay - 1);
        const values = days.map(d => Number(d.billed_credits) || 0);
        const min = Math.min(0, ...values), max = Math.max(0, ...values), range = max - min || 1;
        const x = day => left + (day - 1) * dayWidth;
        const y = value => bottom - (value - min) / range * (bottom - top);
        const svg = svgNode("svg", { class: "trend-chart", viewBox: "0 0 " + width + " " + height, role: "img", "aria-label": year + "年" + month + "月每日累计账单用量趋势" });
        for (let tick = 0; tick < 4; tick++) {
            const value = min + tick * range / 3, ordinate = y(value);
            svg.append(
                svgNode("line", { class: "trend-guide", x1: left, x2: right, y1: ordinate, y2: ordinate }),
                svgNode("text", { class: "trend-axis", x: left - 8, y: ordinate + 4, "text-anchor": "end" }, compact.format(value))
            );
        }
        [1, 8, 15, 22, lastDay].forEach(day => svg.append(svgNode("text", {
            class: "trend-axis", x: x(day), y: height - 7, "text-anchor": "middle"
        }, day + "日")));
        const points = days.map(d => {
            const day = Number(d.record_date.slice(-2)), value = Number(d.billed_credits) || 0;
            return { date: d.record_date, day, value, cx: x(day), cy: y(value) };
        });
        const path = points.map((p, i) => (i > 0 && p.day === points[i - 1].day + 1 ? "L" : "M") + p.cx + " " + p.cy).join(" ");
        svg.append(svgNode("path", { class: "trend-series", d: path, fill: "none" }));
        points.forEach(p => {
            const point = svgNode("g", {
                class: "trend-point" + (p.date === selectedDate ? " is-selected" : ""),
                "data-record-date": p.date, tabindex: "0", role: "button",
                "aria-label": p.date + "，" + number.format(p.value) + " Gross Credits"
            });
            point.append(
                svgNode("title", {}, p.date + " · " + number.format(p.value) + " Gross Credits"),
                svgNode("rect", { class: "trend-hit", x: p.cx - dayWidth / 2, y: top - 6, width: dayWidth, height: bottom - top + 12, fill: "transparent" }),
                svgNode("circle", { class: "trend-dot", cx: p.cx, cy: p.cy, r: p.date === selectedDate ? 5.5 : 3.5 })
            );
            point.addEventListener("click", () => onSelect(p.date));
            point.addEventListener("keydown", event => {
                if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onSelect(p.date); }
            });
            svg.append(point);
        });
        container.append(svg);
    };

    window.renderModelTrend = function (container, options) {
        const year = options.year, month = options.month, days = options.days;
        container.replaceChildren();
        const names = [...new Set(days.flatMap(day => (day.models || []).map(model => model.name)))];
        if (!days.length || !names.length) {
            container.append(htmlNode("p", "当前月份暂无模型历史明细。", "muted"));
            return false;
        }
        const latest = new Map();
        days.forEach(day => (day.models || []).forEach(model => latest.set(model.name, Number(model.billed_credits) || 0)));
        names.sort((a, b) => (latest.get(b) || 0) - (latest.get(a) || 0));
        const lastDay = new Date(year, month, 0).getDate();
        const width = 720, height = 280, left = 54, right = 700, top = 18, bottom = 218;
        const x = day => left + (day - 1) / Math.max(1, lastDay - 1) * (right - left);
        const max = Math.max(1, ...days.flatMap(day => (day.models || []).map(model => Number(model.billed_credits) || 0)));
        const y = value => bottom - value / max * (bottom - top);
        const svg = svgNode("svg", { class: "model-trend-chart", viewBox: "0 0 " + width + " " + height, role: "img", "aria-label": year + "年" + month + "月各模型累计用量趋势" });
        for (let tick = 0; tick < 4; tick++) {
            const value = max * tick / 3, ordinate = y(value);
            svg.append(
                svgNode("line", { class: "trend-guide", x1: left, x2: right, y1: ordinate, y2: ordinate }),
                svgNode("text", { class: "trend-axis", x: left - 8, y: ordinate + 4, "text-anchor": "end" }, compact.format(value))
            );
        }
        [1, 8, 15, 22, lastDay].forEach(day => svg.append(svgNode("text", {
            class: "trend-axis", x: x(day), y: 246, "text-anchor": "middle"
        }, day + "日")));
        names.forEach((name, index) => {
            let segment = [], previousDay = null;
            const flush = () => {
                if (!segment.length) return;
                const d = segment.map((p, i) => (i ? "L" : "M") + p.cx + " " + p.cy).join(" ");
                svg.append(svgNode("path", { class: "model-trend-series", d, fill: "none", stroke: COLORS[index % COLORS.length] }));
                segment = [];
            };
            days.forEach(day => {
                const dayNumber = Number(day.record_date.slice(-2));
                if (previousDay !== null && dayNumber !== previousDay + 1) flush();
                const model = (day.models || []).find(item => item.name === name);
                segment.push({ cx: x(dayNumber), cy: y(model ? Number(model.billed_credits) || 0 : 0) });
                previousDay = dayNumber;
            });
            flush();
        });
        const legend = htmlNode("ul", "", "model-trend-legend");
        names.forEach((name, index) => {
            const item = htmlNode("li", "", "model-trend-legend-item");
            const swatch = htmlNode("i", "", "model-legend-swatch");
            swatch.style.backgroundColor = COLORS[index % COLORS.length];
            item.append(swatch, htmlNode("span", name));
            legend.append(item);
        });
        container.append(svg, legend);
        return true;
    };
})();