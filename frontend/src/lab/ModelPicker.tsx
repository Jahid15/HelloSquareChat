// Provider + model + effort picker, grouped by provider.
import { choiceKey, LlmSettings, ModelChoice, modelOptions } from "./llm";

export default function ModelPicker({ settings, value, onChange, compact }: {
  settings: LlmSettings; value: ModelChoice; onChange: (v: ModelChoice) => void; compact?: boolean;
}) {
  const opts = modelOptions(settings);
  const groups = [...new Set(opts.map((o) => o.group))];
  const isClaude = value.provider === "anthropic";
  return (
    <div className={`model-picker ${compact ? "compact" : ""}`}>
      <label>
        <span className="sr-only">Model</span>
        <select value={choiceKey(value)} onChange={(e) => {
          const o = opts.find((x) => choiceKey(x) === e.target.value);
          if (o) onChange({ ...value, provider: o.provider, model: o.model });
        }}>
          {groups.map((g) => (
            <optgroup key={g} label={g}>
              {opts.filter((o) => o.group === g).map((o) => (
                <option key={choiceKey(o)} value={choiceKey(o)}>{o.model} · {o.price}{o.note ? ` · ${o.note}` : ""}</option>
              ))}
            </optgroup>
          ))}
        </select>
      </label>
      {isClaude && (
        <label title="How much the model thinks before answering. Higher = slower and more expensive.">
          <span className="sr-only">Effort</span>
          <select value={value.effort} onChange={(e) => onChange({ ...value, effort: e.target.value })}>
            {settings.efforts.map((x) => <option key={x} value={x}>effort: {x}</option>)}
          </select>
        </label>
      )}
    </div>
  );
}
