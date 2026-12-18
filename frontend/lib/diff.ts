export interface PaneLine {
  text: string;
  no?: number;
  mark: "same" | "del" | "add" | "empty";
}

export interface AlignedRow {
  left: PaneLine;
  right: PaneLine;
}

interface Op {
  kind: "same" | "del" | "add";
  left?: string;
  right?: string;
  leftNo?: number;
  rightNo?: number;
}

export function align(original: string, patched: string): AlignedRow[] {
  const ops = diffOps(original.replace(/\r\n/g, "\n"), patched.replace(/\r\n/g, "\n"));
  const rows: AlignedRow[] = [];
  let index = 0;
  while (index < ops.length) {
    const op = ops[index];
    if (op.kind === "same") {
      rows.push({
        left: { text: op.left ?? "", no: op.leftNo, mark: "same" },
        right: { text: op.right ?? "", no: op.rightNo, mark: "same" },
      });
      index += 1;
      continue;
    }
    const dels: Op[] = [];
    const adds: Op[] = [];
    while (index < ops.length && ops[index].kind !== "same") {
      if (ops[index].kind === "del") dels.push(ops[index]);
      else adds.push(ops[index]);
      index += 1;
    }
    const width = Math.max(dels.length, adds.length);
    for (let cursor = 0; cursor < width; cursor += 1) {
      const del = dels[cursor];
      const add = adds[cursor];
      rows.push({
        left: del
          ? { text: del.left ?? "", no: del.leftNo, mark: "del" }
          : { text: "", mark: "empty" },
        right: add
          ? { text: add.right ?? "", no: add.rightNo, mark: "add" }
          : { text: "", mark: "empty" },
      });
    }
  }
  return rows;
}

function diffOps(original: string, patched: string): Op[] {
  const left = original.split("\n");
  const right = patched.split("\n");
  const n = left.length;
  const m = right.length;
  const dp: number[][] = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i -= 1) {
    for (let j = m - 1; j >= 0; j -= 1) {
      dp[i][j] = left[i] === right[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const ops: Op[] = [];
  let i = 0;
  let j = 0;
  let leftNo = 1;
  let rightNo = 1;
  while (i < n && j < m) {
    if (left[i] === right[j]) {
      ops.push({ kind: "same", left: left[i], right: right[j], leftNo, rightNo });
      i += 1;
      j += 1;
      leftNo += 1;
      rightNo += 1;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      ops.push({ kind: "del", left: left[i], leftNo });
      i += 1;
      leftNo += 1;
    } else {
      ops.push({ kind: "add", right: right[j], rightNo });
      j += 1;
      rightNo += 1;
    }
  }
  while (i < n) {
    ops.push({ kind: "del", left: left[i], leftNo });
    i += 1;
    leftNo += 1;
  }
  while (j < m) {
    ops.push({ kind: "add", right: right[j], rightNo });
    j += 1;
    rightNo += 1;
  }
  return ops;
}

export function cellRowIndex(rows: AlignedRow[], cellId: string): number {
  const marker = `caliper-cell: ${cellId}`;
  const header = `# %% ${cellId}`;
  return rows.findIndex((row) => row.left.text.includes(marker) || row.left.text.includes(header) || row.right.text.includes(marker) || row.right.text.includes(header));
}
