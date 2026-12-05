import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { SchemaForm, defaultsFor } from "@/components/schema-form";

const schema = {
  properties: {
    steps: { type: "integer" as const, title: "Progress steps", default: 5, minimum: 1 },
    fail: { type: "boolean" as const, title: "Simulate a failure", default: false },
    mode: { enum: ["fast", "slow"], title: "Mode", default: "fast" },
  },
};

describe("SchemaForm", () => {
  it("collects defaults from the schema", () => {
    expect(defaultsFor(schema)).toEqual({ steps: 5, fail: false, mode: "fast" });
  });

  it("renders a control per property and reports changes", () => {
    const onChange = vi.fn();
    render(<SchemaForm schema={schema} value={defaultsFor(schema)} onChange={onChange} />);
    fireEvent.change(screen.getByLabelText("Progress steps"), { target: { value: "9" } });
    expect(onChange).toHaveBeenLastCalledWith({ steps: 9, fail: false, mode: "fast" });
    fireEvent.click(screen.getByLabelText("Simulate a failure"));
    expect(onChange).toHaveBeenLastCalledWith({ steps: 5, fail: true, mode: "fast" });
    expect(screen.getByLabelText("Mode")).toHaveValue("fast");
  });
});
