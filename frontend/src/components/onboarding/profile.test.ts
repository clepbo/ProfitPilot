import { describe, expect, it } from "vitest";
import type { IndustryChoice, ProfileQuestion } from "@/lib/api";
import { answerText, isAnswered, needsNote, setupQuestions, summaryLabel, toggle } from "./profile";

const channels: ProfileQuestion = {
  key: "channels",
  label: "How do customers buy from you?",
  help: "",
  type: "multi",
  options: [
    { value: "in_person", label: "Dine-in" },
    { value: "delivery", label: "Takeaway or delivery" },
    { value: "online", label: "Online orders" },
  ],
  ask_at: "onboarding",
  required: false,
};
const locations: ProfileQuestion = {
  ...channels,
  key: "locations",
  label: "How many outlets do you run?",
  type: "choice",
  options: [
    { value: "one", label: "Just one" },
    { value: "few", label: "2 to 5" },
  ],
};
const later: ProfileQuestion = { ...locations, key: "vat", ask_at: "later" };
const food: IndustryChoice = {
  key: "food",
  label: "Food",
  description: "",
  icon: "food",
  terms: { item: "menu item", items: "menu items", location: "outlet", locations: "outlets" },
  questions: [locations, channels, later],
};

describe("onboarding profile helpers", () => {
  it("asks only the setup questions, in order", () => {
    expect(setupQuestions(food).map((q) => q.key)).toEqual(["locations", "channels"]);
    expect(setupQuestions(undefined)).toEqual([]);
  });

  it("toggles multi answers and keeps option order", () => {
    expect(toggle(channels, ["online"], "in_person")).toEqual(["in_person", "online"]);
    expect(toggle(channels, ["in_person", "online"], "in_person")).toEqual(["online"]);
    expect(toggle(channels, undefined, "delivery")).toEqual(["delivery"]);
  });

  it("says answers in the business's words", () => {
    expect(answerText(channels, ["in_person", "delivery"])).toBe("Dine-in, Takeaway or delivery");
    expect(answerText(channels, [])).toBe("None picked");
    expect(answerText(locations, "few")).toBe("2 to 5");
    expect(summaryLabel(locations, food)).toBe("Outlets");
    expect(summaryLabel(channels, food)).toBe("Customers buy");
  });

  it("knows when a question is answered", () => {
    expect(isAnswered(locations, undefined)).toBe(false);
    expect(isAnswered(locations, "one")).toBe(true);
    expect(isAnswered(channels, [])).toBe(true);
  });

  it("asks for a note only for 'something else'", () => {
    expect(needsNote(food)).toBe(false);
    expect(needsNote({ ...food, key: "other" })).toBe(true);
  });
});
