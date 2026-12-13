export function buildStructuredBiPrompt(request: string, datasetName: string) {
  const cleanRequest = request.trim().replace(/\s+/g, " ");
  const cleanDatasetName = datasetName.trim().replace(/\s+/g, " ") || "the selected dataset";

  return [
    "Analyze the selected business dataset.",
    `Dataset: ${cleanDatasetName}`,
    "",
    "Request:",
    `> ${cleanRequest}`,
    "",
    "Please complete these steps:",
    "1. Profile the schema, identify missing values, inconsistent formats, and duplicates, then standardize appropriate fields without removing or dropping any source rows (0 rows dropped). Preserve the original data and document every proposed change.",
    "2. Calculate relevant business KPIs, explain the calculation and any assumptions, and summarize the most important findings.",
    "3. Detect and explain statistical anomalies or outliers. Flag them for review rather than silently changing source values.",
    "4. Create clear, appropriately labeled charts that directly answer the request and show useful trends or comparisons.",
    "5. Finish with a concise executive summary and a transparent audit of the cleaning, KPI, anomaly, and charting results.",
  ].join("\n");
}
