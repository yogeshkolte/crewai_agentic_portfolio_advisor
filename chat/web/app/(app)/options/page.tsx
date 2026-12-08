import { Markdown } from "@/components/Markdown";
import { OptionsPanel } from "@/components/lists";
import { RunOptionsDesk } from "@/components/reports";
import { LocalTime } from "@/components/ui";
import { getBootstrap } from "@/lib/backend";
import { isActive } from "@/lib/types";

export default async function OptionsPage() {
  const data = await getBootstrap();
  // The blueprint comes from an options_desk run, or from a full run that included the desk.
  const run = data.latest_options_run ?? (data.latest_plan_run?.reports?.options ? data.latest_plan_run : null);
  const blueprint = run?.reports?.options?.markdown;

  return (
    <div className="tab-stack">
      <div className="section-head">
        <div>
          <h2 className="page-title">Options Strategy Desk (Level 4)</h2>
          <p className="muted small-line">Manage your options ticker list and generate full-chain Greeks &amp; volatility strategies.</p>
        </div>
        <RunOptionsDesk
          provider={data.settings.model_provider}
          disabled={data.options.length === 0 || data.runs.some(isActive)}
        />
      </div>

      <OptionsPanel items={data.options} />

      {blueprint && run && (
        <section className="card">
          <div className="row-between" style={{ marginBottom: 8 }}>
            <h3 className="sub-title" style={{ margin: 0 }}>
              Latest Options Blueprint
            </h3>
            <span className="muted small-line">
              <LocalTime iso={run.started_at} />
            </span>
          </div>
          <Markdown markdown={blueprint} />
        </section>
      )}
    </div>
  );
}
