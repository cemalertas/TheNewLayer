import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// jsdom has no `CSS.escape`, which React Aria uses to find a row's element by its key.
if (typeof CSS === "undefined" || typeof CSS.escape !== "function") {
  Object.defineProperty(globalThis, "CSS", {
    configurable: true,
    value: { escape: (value: string) => value.replace(/[^\w-]/g, (char) => `\\${char}`) },
  });
}

afterEach(() => {
  cleanup();
});
