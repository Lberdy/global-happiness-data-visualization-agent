export type CsvValue = string | number | null;

export type CsvTable = {
  headers: string[];
  rows: Record<string, CsvValue>[];
};

const NUMBER_RE = /^-?(?:\d+(?:[.,]\d+)?|\.\d+)(?:e[+-]?\d+)?$/i;

function parseValue(raw: string): CsvValue {
  const value = raw.trim();
  if (value === "") return null;
  if (NUMBER_RE.test(value)) {
    const parsed = Number(value.replace(",", "."));
    if (Number.isFinite(parsed)) return parsed;
  }
  return value;
}

/** Minimal RFC 4180 parser: quotes, escaped quotes, CRLF and a UTF-8 BOM. */
export function parseCsv(text: string): CsvTable {
  const source = text.replace(/^\uFEFF/, "");
  const records: string[][] = [];
  let row: string[] = [];
  let field = "";
  let quoted = false;
  let index = 0;

  const endField = () => {
    row.push(field);
    field = "";
  };
  const endRow = () => {
    endField();
    // Ignore trailing blank line(s), but keep genuinely empty fields.
    if (row.length === 1 && row[0] === "") {
      row = [];
      return;
    }
    records.push(row);
    row = [];
  };

  while (index < source.length) {
    const char = source[index];
    if (quoted) {
      if (char === '"') {
        if (source[index + 1] === '"') {
          field += '"';
          index += 2;
          continue;
        }
        quoted = false;
        index += 1;
        continue;
      }
      field += char;
      index += 1;
      continue;
    }
    if (char === '"') {
      quoted = true;
      index += 1;
      continue;
    }
    if (char === ",") {
      endField();
      index += 1;
      continue;
    }
    if (char === "\n") {
      endRow();
      index += 1;
      continue;
    }
    if (char === "\r") {
      endRow();
      index += source[index + 1] === "\n" ? 2 : 1;
      continue;
    }
    field += char;
    index += 1;
  }
  if (field !== "" || row.length > 0) endRow();

  if (!records.length) return { headers: [], rows: [] };
  const headers = records[0].map((header) => header.trim());
  const rows = records.slice(1).map((values) => {
    const record: Record<string, CsvValue> = {};
    headers.forEach((header, column) => {
      record[header] = column < values.length ? parseValue(values[column]) : null;
    });
    return record;
  });
  return { headers, rows };
}
