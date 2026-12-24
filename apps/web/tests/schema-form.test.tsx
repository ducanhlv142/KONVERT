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
    expect(screen.getByRole("radio", { name: "fast" })).toBeChecked();
    fireEvent.click(screen.getByRole("radio", { name: "slow" }));
    expect(onChange).toHaveBeenLastCalledWith({ steps: 5, fail: false, mode: "slow" });
  });

  it("offers formats as tiles, long lists as a menu, and keeps numbers numbers", () => {
    const onChange = vi.fn();
    const many = {
      properties: {
        target: { enum: ["docx", "pdf", "html", "md", "odt"], title: "Convert to", default: "docx" },
        position: { enum: ["bottom-center", "bottom-right", "bottom-left", "top-center", "top-right"], title: "Position", default: "top-right" },
        angle: { enum: [90, 180, 270], title: "Rotate", default: 90 },
        quality: { type: "integer" as const, title: "Quality", minimum: 1, maximum: 100, default: 90 },
      },
    };
    render(<SchemaForm schema={many} value={defaultsFor(many)} onChange={onChange} />);
    fireEvent.click(screen.getByRole("radio", { name: "PDF" }));
    expect(onChange).toHaveBeenLastCalledWith({ target: "pdf", position: "top-right", angle: 90, quality: 90 });
    expect(screen.getByRole("combobox")).toHaveDisplayValue("Top right");
    fireEvent.click(screen.getByRole("radio", { name: "180°" }));
    expect(onChange).toHaveBeenLastCalledWith({ target: "docx", position: "top-right", angle: 180, quality: 90 });
    fireEvent.change(screen.getByRole("slider"), { target: { value: "40" } });
    expect(onChange).toHaveBeenLastCalledWith({ target: "docx", position: "top-right", angle: 90, quality: 40 });
  });

  it("uses a colour picker for format: color", () => {
    const onChange = vi.fn();
    const colors = { properties: { background: { type: "string" as const, title: "Fill colour", format: "color", default: "#ffffff" } } };
    render(<SchemaForm schema={colors} value={defaultsFor(colors)} onChange={onChange} />);
    const input = screen.getByLabelText("Fill colour");
    expect(input).toHaveAttribute("type", "color");
    fireEvent.change(input, { target: { value: "#00ff00" } });
    expect(onChange).toHaveBeenLastCalledWith({ background: "#00ff00" });
  });
});
