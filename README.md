# Market Scanner

### Cryptocurrency Market Intelligence & Quantitative Research Engine

![Python](https://img.shields.io/badge/Python-3.14-blue)
![Status](https://img.shields.io/badge/Status-Active_Development-green)
![API](https://img.shields.io/badge/API-BloFin-orange)
![Version](https://img.shields.io/badge/Version-0.14.0-purple)
![Platform](https://img.shields.io/badge/Platform-Linux-black)

## Overview

Market Scanner is a Python-based cryptocurrency market
intelligence engine designed to automate market discovery,
technical analysis, and multi-timeframe strategy research.

The project aims to reduce manual chart monitoring through
systematic, data-driven market analysis.

It uses public exchange data and does not require API keys
or trading permissions.

## Current Capabilities

- Scan 500+ USDT markets
- Rank market gainers and losers
- Identify volatility expansion
- Filter markets by estimated trading turnover
- Retrieve historical OHLCV candlesticks
- Calculate EMA 9, EMA 21, and EMA 50
- Measure relative trading volume
- Detect structural support and resistance
- Classify momentum and breakout conditions
- Analyze multiple timeframes
- Export research results to CSV

## Architecture

```mermaid
flowchart TD
    A[BloFin Public API] --> B[Market Scanner]
    B --> C[Liquidity Filter]
    C --> D[Volatility Filter]
    D --> E[Candlestick Engine]
    E --> F[Technical Indicators]
    F --> G[Strategy Engine]
    G --> H[Multi-Timeframe Confluence]
    H --> I[Ranked Research Watchlist]
    I --> J[CSV Export]
    I -. Planned .-> K[Limitless Dashboard]
```

## Technology Stack

| Technology | Purpose |
|---|---|
| Python | Core application |
| Pandas | Financial data processing |
| NumPy | Numerical analysis |
| HTTPX | Exchange API integration |
| FastAPI | REST API |
| Pytest | Automated testing |
| Ubuntu | Development environment |
| Kubernetes | Planned orchestration |
| Podman | Planned containerization |

## Installation

```bash
git clone https://github.com/gamboaesai/market-scanner.git
cd market-scanner

python3 -m venv .venv
source .venv/bin/activate

pip install -r requirements.txt
mkdir -p data
```

## Usage

### Scan the cryptocurrency market

```bash
python app/scanner.py
```

### Analyze an individual cryptocurrency

```bash
python app/candles.py --symbol EVAA-USDT --timeframe 5m
```

### Scan for momentum and structural breakouts

```bash
python app/strategy.py --timeframe 5m --limit 25
```

### Scan higher-turnover markets

```bash
python app/strategy.py --timeframe 1H --limit 25 --min-volume 1000000
```

### Multi-timeframe confluence

```bash
python app/confluence.py --limit 25
```

## Strategy Scoring

The experimental strategy engine evaluates four conditions:

| Condition | Score |
|---|---:|
| Bullish EMA alignment | 25 |
| Structural breakout | 25 |
| Relative volume >= 2x | 25 |
| Candle appreciation >= 1% | 25 |
| Maximum score | 100 |

Scores represent rule satisfaction, not probabilities
of successful trades.

## Multi-Timeframe Confluence

| Timeframe | Weight |
|---|---:|
| 5-minute momentum | 25% |
| 15-minute structure | 35% |
| 1-hour trend | 40% |

These weights are preliminary research parameters
and have not yet been validated through backtesting.

## Initial Test Results

During initial live testing:

- 501 USDT markets retrieved
- 75 successful strategy evaluations
- Three timeframes evaluated
- Zero failed requests during the recorded tests

These results demonstrate initial API connectivity
and application functionality, not trading profitability.

## Project Structure

```text
market-scanner/
├── app/
│   ├── scanner.py
│   ├── candles.py
│   ├── strategy.py
│   └── confluence.py
├── requirements.txt
├── .gitignore
└── README.md
```

## Development Roadmap

- [x] Public market data integration
- [x] Market volatility scanner
- [x] Historical candlestick engine
- [x] Technical indicator calculations
- [x] Relative volume detection
- [x] Strategy scoring engine
- [x] CSV export
- [ ] Validate multi-timeframe confluence engine
- [x] Volume anomaly detection
- [ ] Capitulation detection
- [ ] BANK momentum strategy
- [ ] Fibonacci target projections
- [x] Historical backtesting
- [x] Automated unit tests
- [ ] WebSocket market streaming
- [x] REST API
- [x] Browser-based trading dashboard
- [ ] Automated research alerts
- [ ] Kubernetes deployment

## Related Projects

Market Scanner is part of a broader ecosystem
of independent financial technology projects.

| Project | Purpose |
|---|---|
| [ClusterPulse](https://github.com/gamboaesai/clusterpulse) | Kubernetes infrastructure monitoring |
| Market Scanner | Market intelligence and quantitative research |
| Limitless | Planned financial visualization platform |

## Disclaimer

This software is intended for educational and research
purposes only.

Strategy classifications are experimental and have not
been validated for live trading. Cryptocurrency markets
involve significant financial risk.

The application does not execute trades.

## Author

**Esai J. Gamboa**

Independent developer focused on infrastructure engineering,
automation, financial technology, and quantitative research.

GitHub: https://github.com/gamboaesai


## Market Research Dashboard

![Market Scanner Dashboard](docs/dashboard.png)

The browser-based research terminal provides multi-timeframe
rankings, relative volume monitoring, market classifications,
and automatically refreshed scan results.

### Launch the Dashboard

Run the confluence scanner:

```bash
python app/confluence.py --limit 25

```

Start the web server:

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8030
```

Open http://127.0.0.1:8030 in your browser.


## Version 0.14.0 — Quantitative Research Terminal

### New Capabilities

- Persistent SQLite market history
- Historical momentum intelligence
- Multi-timeframe volume intelligence
- Unified historical backtesting engine
- Fixed and ATR-based stop losses
- Automated strategy parameter experiments
- Interactive strategy research leaderboard

### Research Milestones

| Metric | Result |
|---|---:|
| Historical candles collected | 40,000 |
| Markets backtested | 4 |
| Strategy configurations evaluated | 216 |
| Positive simulated configurations | 23 |
| Automated tests passed | 9 |

### Research Limitations

All backtesting results are exploratory and require
independent out-of-sample validation.

Simulated execution does not fully account for funding,
order-book liquidity or exchange-specific constraints.

The platform does not execute live trades.

## License

Market Scanner is released under the MIT License.

See the LICENSE file for details.
