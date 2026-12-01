import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(import.meta.dirname, "..");

/** Every source file under `dir` (empty when `dir` does not exist), test files excluded. */
function sourceFiles(dir: string): string[] {
  let names: string[];
  try {
    names = readdirSync(dir);
  } catch {
    return [];
  }
  return names.flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sourceFiles(path);
    return /\.(ts|tsx|css)$/.test(name) && !/\.test\.(ts|tsx)$/.test(name) ? [path] : [];
  });
}

function dataViews(): string[] {
  return [...sourceFiles(join(SRC, "features")), ...sourceFiles(join(SRC, "routes"))];
}

function offenders(files: string[], pattern: RegExp): string[] {
  return files.flatMap((file) => {
    const text = readFileSync(file, "utf8");
    return pattern.test(text) ? [relative(SRC, file)] : [];
  });
}

describe("the design boundary", () => {
  it("has no className, style or colour in data views", () => {
    const pattern = /className=|style=\{|#[0-9a-f]{3,8}\b|rgb\(|hsl\(|oklch\(/i;
    expect(offenders(dataViews(), pattern)).toEqual([]);
  });

  it("imports no styling library in data views", () => {
    const pattern = /react-aria-components|tailwind/i;
    expect(offenders(dataViews(), pattern)).toEqual([]);
  });

  it("keeps every colour and size in tokens.css", () => {
    const ui = sourceFiles(join(SRC, "design", "ui"));
    expect(ui.length).toBeGreaterThan(0);
    const pattern = /#[0-9a-f]{3,8}\b|\b\d+(\.\d+)?(px|rem|em)\b|rgba?\(|hsla?\(|oklch\(/i;
    expect(offenders(ui, pattern)).toEqual([]);
  });
});
