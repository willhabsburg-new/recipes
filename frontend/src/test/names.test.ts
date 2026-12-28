import { describe, expect, it } from "vitest";

import { nameList } from "../lib/names";

describe("nameList", () => {
  it("names one or two people, then counts the rest", () => {
    expect(nameList(["George"])).toBe("George");
    expect(nameList(["George", "Ann"])).toBe("George and Ann");
    expect(nameList(["George", "Ann", "Bo"], 5)).toBe("George and 4 others");
    expect(nameList(["you", "George"], 3)).toBe("you and 2 others");
  });
});
