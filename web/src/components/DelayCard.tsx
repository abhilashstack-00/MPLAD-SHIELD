import { useScored } from "../data/loadScored";
import { formatNumber, formatPct } from "../lib/format";
import type { Work } from "../types/scored";

/**
 * The delay forecast for one work, with the counts it rests on.
 *
 * Shown away from the risk score because it is not part of it. Works that have
 * finished, or have already passed the mark, have no forecast and no card.
 */
export function DelayCard({ work }: { work: Work }) {
  const { delay_forecast: forecast } = useScored();
  if (work.delay_chance == null || !forecast) return null;

  return (
    <section className="card">
      <h2 className="card__title">Delay forecast</h2>
      <dl className="kv">
        <dt>Forecast</dt>
        <dd>{work.delay_band}</dd>
        <dt>Chance it is still open {formatNumber(forecast.horizon_days)} days after sanction</dt>
        <dd>{formatPct(work.delay_chance * 100)}</dd>
        <dt>Usual for a work of this age</dt>
        <dd>{formatPct((work.delay_usual_chance ?? 0) * 100)}</dd>
        <dt>Days left until that mark</dt>
        <dd>{formatNumber(work.delay_days_left)}</dd>
      </dl>
      {(work.delay_factors ?? []).length > 0 && (
        <div className="table-wrap" style={{ marginTop: "var(--space-4)" }}>
          <table className="data">
            <thead>
              <tr>
                <th scope="col">Compared by</th>
                <th scope="col">Group</th>
                <th scope="col" className="num">Finished</th>
                <th scope="col" className="num">Usual number</th>
              </tr>
            </thead>
            <tbody>
              {work.delay_factors?.map((f) => (
                <tr key={f.factor} style={{ cursor: "default" }}>
                  <td>{f.factor}</td>
                  <td>{f.name}</td>
                  <td className="num">{formatNumber(f.finished)}</td>
                  <td className="num">{formatNumber(f.expected)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="muted" style={{ fontSize: 13, marginBottom: 0 }}>
        A forecast, not a finding, and not part of the risk indicator. Fewer
        finished works than usual can also mean completions are not being entered.
      </p>
    </section>
  );
}
