(() => {
    const panel = document.createElement("section");

    panel.style.cssText = `
        background: #111827;
        border: 1px solid #263449;
        border-radius: 12px;
        padding: 24px;
        margin: 24px auto;
        color: #e2e8f0;
        overflow-x: auto;
    `;

    panel.innerHTML = `
        <h2 style="color:#2dd4bf">
            QUANTITATIVE STRATEGY RESEARCH
        </h2>

        <p style="color:#fbbf24">
            EXPLORATORY RESEARCH — SIMULATION ONLY
        </p>

        <div id="bt-metrics" style="
            display:grid;
            grid-template-columns:repeat(auto-fit,minmax(160px,1fr));
            gap:16px;
            margin:24px 0;
        "></div>

        <div style="
            display:flex;
            flex-wrap:wrap;
            gap:12px;
            margin-bottom:20px;
        ">
            <select id="bt-market">
                <option value="">All markets</option>
            </select>

            <select id="bt-strategy">
                <option value="">All strategies</option>
                <option value="momentum">Momentum</option>
                <option value="retest">Retest</option>
                <option value="multiframe">Multi-timeframe</option>
            </select>

            <select id="bt-stop">
                <option value="">All stop methods</option>
                <option value="fixed">Fixed</option>
                <option value="atr">ATR</option>
            </select>

            <select id="bt-sort">
                <option value="return_pct">Highest return</option>
                <option value="profit_factor">Profit factor</option>
                <option value="expectancy">Expectancy</option>
                <option value="max_drawdown">Lowest drawdown</option>
                <option value="win_rate">Win rate</option>
            </select>

            <label>
                <input id="bt-qualified" type="checkbox" checked>
                Minimum 20 trades
            </label>

            <label>
                <input id="bt-profitable" type="checkbox">
                Profitable only
            </label>
        </div>

        <p id="bt-status">Loading research results...</p>

        <table style="width:100%;border-collapse:collapse">
            <thead>
                <tr>
                    <th>Market</th>
                    <th>Strategy</th>
                    <th>Stop</th>
                    <th>R:R</th>
                    <th>Hold</th>
                    <th>Trades</th>
                    <th>Win %</th>
                    <th>Return %</th>
                    <th>P&L</th>
                    <th>PF</th>
                    <th>Drawdown</th>
                    <th>Expectancy</th>
                    <th>Avg R</th>
                    <th>Fees</th>
                </tr>
            </thead>
            <tbody id="bt-rows"></tbody>
        </table>
    `;

    document.body.appendChild(panel);

    const el = id => document.getElementById(id);

    panel.querySelectorAll("select").forEach(select => {
        select.style.cssText = `
            background:#1e293b;
            color:#e2e8f0;
            border:1px solid #334155;
            padding:10px;
            border-radius:6px;
        `;
    });

    let results = [];

    function format(value, digits = 2) {
        return value == null
            ? "N/A"
            : Number(value).toFixed(digits);
    }

    function metric(label, value) {
        const card = document.createElement("div");

        card.style.cssText = `
            background:#1e293b;
            padding:18px;
            border-radius:8px;
        `;

        const title = document.createElement("div");
        title.textContent = label;
        title.style.color = "#94a3b8";

        const number = document.createElement("strong");
        number.textContent = value;
        number.style.cssText = `
            display:block;
            font-size:28px;
            color:#2dd4bf;
            margin-top:8px;
        `;

        card.append(title, number);
        el("bt-metrics").appendChild(card);
    }

    function render() {

        const market = el("bt-market").value;
        const strategy = el("bt-strategy").value;
        const stop = el("bt-stop").value;
        const sort = el("bt-sort").value;

        let filtered = results.filter(row =>
            (!market || row.symbol === market) &&
            (!strategy || row.strategy === strategy) &&
            (!stop || row.stop_mode === stop) &&
            (!el("bt-qualified").checked || row.trades >= 20) &&
            (!el("bt-profitable").checked || row.net_pnl > 0)
        );

        filtered.sort((a, b) => {
            if (a[sort] == null) return 1;
            if (b[sort] == null) return -1;

            return sort === "max_drawdown"
                ? a[sort] - b[sort]
                : b[sort] - a[sort];
        });

        el("bt-rows").replaceChildren();

        filtered.forEach(row => {

            const tr = document.createElement("tr");

            const values = [
                row.symbol,
                row.strategy,
                row.stop_mode,
                format(row.reward_risk, 1),
                row.hold_minutes + "m",
                row.trades,
                format(row.win_rate) + "%",
                format(row.return_pct) + "%",
                "$" + format(row.net_pnl),
                format(row.profit_factor),
                format(row.max_drawdown) + "%",
                "$" + format(row.expectancy),
                format(row.average_r),
                "$" + format(row.fees)
            ];

            values.forEach((value, index) => {
                const td = document.createElement("td");

                td.textContent = value;
                td.style.cssText = `
                    padding:10px;
                    border-bottom:1px solid #263449;
                    white-space:nowrap;
                `;

                if ([7, 8, 11, 12].includes(index)) {
                    const keys = {
                        7: "return_pct",
                        8: "net_pnl",
                        11: "expectancy",
                        12: "average_r"
                    };

                    const number = row[keys[index]];

                    td.style.color = number == null
                        ? "#94a3b8"
                        : number > 0
                        ? "#4ade80"
                        : number < 0
                        ? "#f87171"
                        : "#e2e8f0";
                }

                tr.appendChild(td);
            });

            el("bt-rows").appendChild(tr);
        });

        el("bt-status").textContent =
            `Showing ${filtered.length} of ${results.length} experiments`;
    }

    async function load() {
        try {
            const response = await fetch("/api/backtests");

            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }

            const data = await response.json();

            results = data.results;

            el("bt-metrics").replaceChildren();

            metric("Experiments", data.experiments);
            metric("Profitable", data.profitable);
            metric("Profitable / 20+ trades", data.qualified_profitable);
            metric("Markets tested", data.markets);
            metric("Best return / 20+ trades",
                format(data.best_return) + "%");

            [...new Set(results.map(row => row.symbol))]
                .sort()
                .forEach(symbol => {
                    const option = document.createElement("option");
                    option.value = symbol;
                    option.textContent = symbol;
                    el("bt-market").appendChild(option);
                });

            render();

        } catch (error) {
            el("bt-status").textContent =
                "Research data unavailable: " + error.message;
        }
    }

    [
        "bt-market",
        "bt-strategy",
        "bt-stop",
        "bt-sort",
        "bt-qualified",
        "bt-profitable"
    ].forEach(id => {
        el(id).addEventListener("change", render);
    });

    load();
})();
