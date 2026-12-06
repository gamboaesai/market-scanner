const volumePanel = document.createElement("div");

volumePanel.className = "panel";

volumePanel.innerHTML = `
<h2>VOLUME INTELLIGENCE RADAR</h2>

<div id="volume-status" class="subtitle">
    Loading volume intelligence...
</div>

<div style="display:flex;gap:12px;margin:20px 0;flex-wrap:wrap">

<select id="volume-timeframe"
style="background:#101827;color:white;padding:10px;border:1px solid #334155">
    <option value="ALL">All timeframes</option>
    <option value="5m">5 Minutes</option>
    <option value="15m">15 Minutes</option>
    <option value="1H">1 Hour</option>
</select>

<select id="volume-event"
style="background:#101827;color:white;padding:10px;border:1px solid #334155">
    <option value="ALL">All events</option>
    <option>EXTREME VOLUME ANOMALY</option>
    <option>BULLISH IGNITION</option>
    <option>BEARISH EXPANSION</option>
    <option>CAPITULATION CANDIDATE</option>
    <option>ABSORPTION CANDIDATE</option>
    <option>VOLUME EXPANSION</option>
    <option>NORMAL ACTIVITY</option>
    <option>LOW TURNOVER</option>
    <option>INSUFFICIENT VOLUME BASELINE</option>
</select>

</div>

<div style="overflow-x:auto">
<table>
<thead>
<tr>
    <th>Market</th>
    <th>Timeframe</th>
    <th>RVOL</th>
    <th>Quote Volume</th>
    <th>Body %</th>
    <th>Range %</th>
    <th>Upper Wick</th>
    <th>Lower Wick</th>
    <th>Candle Time</th>
    <th>Event</th>
</tr>
</thead>
<tbody id="volume-rows"></tbody>
</table>
</div>
`;

document.getElementById("momentum-rows")
    .closest(".panel")
    .after(volumePanel);

let volumeResults = [];

const eventColors = {
    "BULLISH IGNITION": "#34d399",
    "BEARISH EXPANSION": "#f87171",
    "CAPITULATION CANDIDATE": "#fb923c",
    "ABSORPTION CANDIDATE": "#60a5fa",
    "EXTREME VOLUME ANOMALY": "#c084fc",
    "VOLUME EXPANSION": "#facc15",
    "LOW TURNOVER": "#64748b",
    "NORMAL ACTIVITY": "#94a3b8"
};

function renderVolume() {
    const timeframe =
        document.getElementById("volume-timeframe").value;

    const event =
        document.getElementById("volume-event").value;

    const tbody = document.getElementById("volume-rows");

    tbody.replaceChildren();

    const rows = volumeResults.filter(row =>
        (timeframe === "ALL" || row.timeframe === timeframe)
        &&
        (event === "ALL" || row.volume_event === event)
    );

    rows.sort((a, b) => (b.rvol ?? -1) - (a.rvol ?? -1));

    rows.forEach(row => {
        const tr = document.createElement("tr");

        const values = [
            row.symbol,
            row.timeframe,
            row.rvol === null ? "N/A" : row.rvol.toFixed(2) + "x",
            Number(row.quote_volume).toLocaleString(),
            row.body_pct + "%",
            row.range_pct + "%",
            row.upper_wick_pct + "%",
            row.lower_wick_pct + "%",
            new Date(row.candle_time).toLocaleTimeString(),
            row.volume_event
        ];

        values.forEach((value, index) => {
            const td = document.createElement("td");
            td.textContent = value;

            if (index === 4) {
                td.style.color = row.body_pct > 0
                    ? "#34d399"
                    : row.body_pct < 0
                    ? "#f87171"
                    : "#94a3b8";
            }

            if (index === 9) {
                td.style.color =
                    eventColors[row.volume_event] || "#94a3b8";

                td.style.fontWeight = "bold";
            }

            tr.appendChild(td);
        });

        tbody.appendChild(tr);
    });

    if (!rows.length) {
        const tr = document.createElement("tr");
        const td = document.createElement("td");
        td.colSpan = 10;
        td.textContent = "No matching observations";
        tr.appendChild(td);
        tbody.appendChild(tr);
    }
}

async function refreshVolume() {
    const status = document.getElementById("volume-status");

    try {
        const response = await fetch(
            "/api/volume",
            {cache: "no-store"}
        );

        if (!response.ok) {
            throw new Error("Volume API unavailable");
        }

        const data = await response.json();

        volumeResults = data.results;

        const updated = new Date(data.updated_at);

        const age = Math.max(
            0,
            Math.floor((Date.now() - updated.getTime()) / 1000)
        );

        const state = age > 600
            ? "STALE SNAPSHOT"
            : "RECENT SNAPSHOT";

        status.textContent =
            `${state} | ${data.observations} observations | ` +
            `Updated: ${updated.toLocaleString()} | Age: ${age}s`;

        renderVolume();

    } catch (error) {
        status.textContent =
            "API ERROR | Volume intelligence unavailable";
    }
}

document.getElementById("volume-timeframe")
    .addEventListener("change", renderVolume);

document.getElementById("volume-event")
    .addEventListener("change", renderVolume);

refreshVolume();

setInterval(refreshVolume, 5000);
