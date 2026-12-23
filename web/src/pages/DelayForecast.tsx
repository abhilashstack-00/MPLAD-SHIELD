import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { EmptyState } from "../components/EmptyState";
import { ExportButton } from "../components/ExportButton";
import { ModeBanner } from "../components/ModeBanner";
import { StatCard } from "../components/StatCard";
import { useScored } from "../data/loadScored";
import { formatDate, formatINRCompact, formatNumber, formatPct } from "../lib/format";
import type { Work } from "../types/scored";

const PAGE_SIZE = 100;

/** How far above the usual chance for its age a work sits. Used for order only. */
const aboveUsual = (w: Work) => (w.delay_chance ?? 0) - (w.delay_usual_chance ?? 0);

/**
 * Recent works likely to still be open at the review mark.
 *
 * The record on past dates comes before the list. A forecast shown without its
 * error rate asks for trust it has not earned, so a reader sees how often it was
 * right, and how a simple guess would have done, before any single work.
 */
export function DelayForecast() {
  const { works, meta, delay_forecast: forecast } = useScored();
  const [state, setState] = useState("");
  const [band, setBand] = useState("");
  const [visible, setVisible] = useState(PAGE_SIZE);
  const navigate = useNavigate();

  // Works from slow groups with time left come first. Ordering by the chance
  // alone would only list works that are a few days from the mark.
  const rated = useMemo(
    () =>
      works
        .filter((w) => w.delay_chance != null)
        .sort((a, b) => aboveUsual(b) - aboveUsual(a) || a.work_id.localeCompare(b.work_id)),
    [works]
  );
  const states = useMemo(
    () => Array.from(new Set(rated.map((w) => w.state).filter(Boolean))).sort() as string[],
    [rated]
  );
  const rows = useMemo(
    () => rated.filter((w) => (!state || w.state === state) && (!band || w.delay_band === band)),
    [rated, state, band]
  );

  if (!forecast?.available) {
    return <EmptyState title="No delay forecast in this run" body={forecast?.reason} />;
  }

  const days = formatNumber(forecast.horizon_days);
  const [top] = forecast.bands;
  const open = (id: string) => navigate(`/works/${encodeURIComponent(id)}`);

  return (
    <div className="stack">
      <div className="page-head">
        <h1>Delay forecast</h1>
        <p>
          Which recent works are likely to still be open {days} days after they were
          sanctioned.
        </p>
      </div>

      <ModeBanner
        mode={meta.data_mode}
        source={meta.data_source}
        asOf={meta.as_of_date}
        engine={meta.engine_version}
      />

      <p className="disclaimer">
        This is a forecast, not a finding, and it never changes a risk score. It
        learns how fast each district, state and type of work has finished before.
        A slow pace can also mean completions are not being entered in the portal.
        The {days}-day mark is {forecast.horizon_note}
      </p>

      <div className="grid grid--3">
        <StatCard
          label="Works with a forecast"
          value={formatNumber(forecast.rated)}
          sub={`Open and under ${days} days old, worth ${formatINRCompact(forecast.rated_value)}`}
        />
        <StatCard
          label={top.band}
          value={formatNumber(top.works)}
          sub={`On past dates, ${formatPct(top.stayed_open_pct)} of such works did`}
        />
        <StatCard
          label="Ranked right on past dates"
          value={formatPct(forecast.average.ranked_right_pct)}
          sub={`Guessing by age or by state alone: ${formatPct(
            forecast.average.age_only_pct
          )} and ${formatPct(forecast.average.state_only_pct)}`}
        />
      </div>

      <section className="card">
        <h2 className="card__title">How it did on past dates</h2>
        <p style={{ marginTop: 0 }}>
          The model was taken back to each date below, given only what was known on
          that day, and checked against what then happened. “Ranked right” takes one
          work that stayed open and one that finished, and asks how often the forecast
          gave the higher chance to the one that stayed open. A coin toss gets 50%.
        </p>
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th scope="col">Date</th>
                <th scope="col" className="num">Works rated</th>
                <th scope="col" className="num">Stayed open</th>
                <th scope="col" className="num">Ranked right</th>
                <th scope="col" className="num">By age only</th>
                <th scope="col" className="num">By state only</th>
              </tr>
            </thead>
            <tbody>
              {forecast.test_dates.map((t) => (
                <tr key={t.date} style={{ cursor: "default" }}>
                  <td>{formatDate(t.date)}</td>
                  <td className="num">{formatNumber(t.rated)}</td>
                  <td className="num">{formatPct(t.stayed_open_pct)}</td>
                  <td className="num score-cell">{formatPct(t.ranked_right_pct)}</td>
                  <td className="num muted">{formatPct(t.age_only_pct)}</td>
                  <td className="num muted">{formatPct(t.state_only_pct)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <h2 className="card__title">What the forecast said, and what happened</h2>
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th scope="col">Forecast</th>
                <th scope="col" className="num">Works now</th>
                <th scope="col" className="num">Past works tested</th>
                <th scope="col" className="num">Forecast said</th>
                <th scope="col" className="num">Really stayed open</th>
              </tr>
            </thead>
            <tbody>
              {forecast.bands.map((b) => (
                <tr key={b.band} style={{ cursor: "default" }}>
                  <td>{b.band}</td>
                  <td className="num">{formatNumber(b.works)}</td>
                  <td className="num">{formatNumber(b.tested)}</td>
                  <td className="num">{formatPct(b.said_pct)}</td>
                  <td className="num score-cell">{formatPct(b.stayed_open_pct)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <div className="grid grid--2">
          <select
            className="input"
            value={state}
            onChange={(e) => {
              setState(e.target.value);
              setVisible(PAGE_SIZE);
            }}
            aria-label="Filter by state"
          >
            <option value="">All states</option>
            {states.map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
          <select
            className="input"
            value={band}
            onChange={(e) => {
              setBand(e.target.value);
              setVisible(PAGE_SIZE);
            }}
            aria-label="Filter by forecast"
          >
            <option value="">All forecasts</option>
            {forecast.bands.map((b) => (
              <option key={b.band} value={b.band}>{b.band}</option>
            ))}
          </select>
        </div>
        <p className="muted" style={{ fontSize: 13 }}>
          {formatNumber(rows.length)} works, starting with those furthest above the
          usual chance for their age.
        </p>
        <div className="chips">
          <ExportButton rows={rows} name="delay_forecast" />
        </div>
      </section>

      <section className="card" style={{ padding: 0 }}>
        <div className="table-wrap" style={{ maxHeight: 640, overflowY: "auto" }}>
          <table className="data">
            <thead>
              <tr>
                <th scope="col">Work ID</th>
                <th scope="col">Description</th>
                <th scope="col">District</th>
                <th scope="col" className="num">Sanctioned</th>
                <th scope="col" className="num">Days left</th>
                <th scope="col" className="num">Chance still open</th>
                <th scope="col" className="num">Usual</th>
                <th scope="col">Why</th>
              </tr>
            </thead>
            <tbody>
              {rows.slice(0, visible).map((w) => (
                <tr
                  key={w.work_id}
                  tabIndex={0}
                  onClick={() => open(w.work_id)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") open(w.work_id);
                  }}
                >
                  <td className="mono">{w.work_id}</td>
                  <td>{(w.work_description ?? "—").slice(0, 52)}</td>
                  <td>{w.district ?? "—"}</td>
                  <td className="num">{formatINRCompact(w.sanction_amount)}</td>
                  <td className="num">{formatNumber(w.delay_days_left)}</td>
                  <td className="num score-cell">{formatPct((w.delay_chance ?? 0) * 100)}</td>
                  <td className="num muted">{formatPct((w.delay_usual_chance ?? 0) * 100)}</td>
                  <td className="muted">{w.delay_reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {rows.length > visible && (
          <div style={{ padding: "var(--space-4)" }}>
            <button
              type="button"
              className="chip"
              onClick={() => setVisible((v) => v + PAGE_SIZE)}
            >
              Show {formatNumber(Math.min(PAGE_SIZE, rows.length - visible))} more
            </button>
          </div>
        )}
      </section>
    </div>
  );
}
