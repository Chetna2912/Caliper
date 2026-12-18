const apiBase = process.env.NEXT_PUBLIC_API_BASE;
export const API_BASE = apiBase === undefined ? "http://127.0.0.1:8000" : apiBase;

export function metric(value: number | null | undefined, digits = 3): string {
  if (value == null || Number.isNaN(value)) return "—";
  return value.toFixed(digits);
}

export function money(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "$0.00";
  if (value === 0) return "$0.00";
  return value < 0.01 ? `$${value.toFixed(4)}` : `$${value.toFixed(2)}`;
}

export function layerLabel(layer: string): string {
  const labels: Record<string, string> = {
    ast: "AST",
    duckdb: "DuckDB",
    adversarial_xgb: "XGBoost",
    nbclient: "nbclient",
    claude: "Claude",
  };
  return labels[layer] ?? layer;
}

export function categoryLabel(category: string): string {
  return category.replaceAll("_", " ");
}

export const chipCritical =
  "border-red-200 bg-red-50 text-red-600 dark:border-red-900 dark:bg-red-950 dark:text-red-400";
export const chipWarning =
  "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-400";
export const chipPass =
  "border-green-200 bg-green-50 text-green-700 dark:border-green-900 dark:bg-green-950 dark:text-green-400";
export const chipNeutral =
  "border-zinc-200 bg-zinc-50 text-zinc-600 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300";
export const chipQuiet =
  "border-zinc-200 bg-white text-zinc-500 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-400";
export const textCritical = "text-red-600 dark:text-red-400";
export const textWarning = "text-amber-700 dark:text-amber-400";
export const textPass = "text-green-700 dark:text-green-400";

export function severityClass(severity: string): string {
  if (severity === "critical") return chipCritical;
  if (severity === "high" || severity === "medium") return chipWarning;
  return chipNeutral;
}

export function flagClass(flag: string | null): string {
  if (flag === "leakage") return chipCritical;
  if (flag === "non-monotonic" || flag === "drift" || flag === "nulls") return chipWarning;
  if (flag === "target" || flag === "datetime") return chipNeutral;
  return chipQuiet;
}
