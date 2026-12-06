const momentumPanel = document.createElement("div");

momentumPanel.className = "panel";

momentumPanel.innerHTML = `
    <h2>MOMENTUM INTELLIGENCE</h2>

    <div id="momentum-status" class="subtitle">
        Loading historical intelligence...
    </div>

    <table>
        <thead>
            <tr>
                <th>Market</th>
                <th>Previous Score</th>
                <th>Current Score</th>
                <th>Score Change</th>
                <th>Price Change</th>
                <th>RVOL 5m</th>
                <th>RVOL Change</th>
                <th>Observations</th>
                <th>Status</th>
            </tr>
        </thead>
        <tbody id="momentum-rows"></tbody>
    </table>
`;

const leaderboard = document.querySelector(".panel");

leaderboard.after(momentumPanel);


function signedNumber(value, decimals = 2) {
    const number = Number(value);

    return (number > 0 ? "+" : "") +
        number.toFixed(decimals);
}


function addCell(tr, value, color = null) {
    const td = document.createElement("td");

    td.textContent = value;

    if (color) {
        td.style.color = color;
        td.style.fontWeight = "bold";
    }

    tr.appendChild(td);
}


function changeColor(value) {
    if (value > 0) return "#34d399";
    if (value < 0) return "#f87171";

    return "#8493a8";
}


async function refreshMomentum() {
    const status = document.getElementById(
        "momentum-status"
    );

    try {
        const response = await fetch("/api/momentum", {
            cache: "no-store"
        });

        if (!response.ok) {
            throw new Error("Momentum API unavailable");
        }

        const data = await response.json();

        const rows = data.results.sort(
            (a, b) => b.score_change - a.score_change
        );

        const tbody = document.getElementById(
            "momentum-rows"
        );

        tbody.replaceChildren();

        rows.forEach(row => {
            const tr = document.createElement("tr");

            addCell(tr, row.symbol);
            addCell(tr, row.previous_score);
            addCell(tr, row.current_score);

            addCell(
                tr,
                signedNumber(row.score_change),
                changeColor(row.score_change)
            );

            addCell(
                tr,
                signedNumber(row.price_change_pct) + "%",
                changeColor(row.price_change_pct)
            );

            addCell(
                tr,
                Number(row.rvol_5m).toFixed(2) + "x"
            );

            addCell(
                tr,
                signedNumber(row.rvol_change) + "x",
                changeColor(row.rvol_change)
            );

            addCell(tr, row.observations);

            addCell(
                tr,
                row.status,
                changeColor(row.score_change)
            );

            tbody.appendChild(tr);
        });

        const updated = new Date(data.updated_at);

        const age = Math.max(
            0,
            Math.floor((Date.now() - updated.getTime()) / 1000)
        );

        const state = age > 600
            ? "STALE SNAPSHOT"
            : "RECENT SNAPSHOT";

        status.textContent =
            `${state} | ${rows.length} markets | ` +
            `Updated: ${updated.toLocaleString()} | Age: ${age}s`;

    } catch (error) {
        status.textContent =
            "API ERROR | Historical intelligence unavailable";
    }
}


refreshMomentum();

setInterval(refreshMomentum, 5000);
