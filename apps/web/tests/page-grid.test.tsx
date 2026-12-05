import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { PageGrid } from "@/components/page-grid";
import { initialPages, type PageItem } from "@/lib/pages";

function Harness({ onState }: { onState: (p: PageItem[]) => void }) {
  const [pages, setPages] = useState(initialPages(3));
  return (
    <PageGrid
      fileId={"f".repeat(22)}
      pageCount={3}
      value={pages}
      onChange={(p) => {
        setPages(p);
        onState(p);
      }}
    />
  );
}

describe("PageGrid", () => {
  it("renders one thumbnail per page from the API", () => {
    render(<Harness onState={() => {}} />);
    const imgs = screen.getAllByRole("img");
    expect(imgs).toHaveLength(3);
    expect(imgs[1].getAttribute("src")).toBe(`/api/files/${"f".repeat(22)}/pages/2/thumb?w=160`);
  });

  it("reorders, rotates, deletes and resets", () => {
    let latest: PageItem[] = [];
    render(<Harness onState={(p) => (latest = p)} />);
    fireEvent.click(screen.getAllByLabelText("Move right")[0]);
    expect(latest.map((p) => p.page)).toEqual([2, 1, 3]);
    fireEvent.click(screen.getAllByLabelText("Rotate right")[0]);
    expect(latest[0]).toEqual({ page: 2, rotate: 90 });
    fireEvent.click(screen.getAllByLabelText("Delete page")[2]);
    expect(latest.map((p) => p.page)).toEqual([2, 1]);
    expect(screen.getByTestId("page-summary")).toHaveTextContent("2 / 3");
    fireEvent.click(screen.getByText("Reset"));
    expect(latest).toEqual(initialPages(3));
  });

  it("never lets the last page be deleted", () => {
    render(<PageGrid fileId={"f".repeat(22)} pageCount={1} value={initialPages(1)} onChange={() => {}} />);
    expect(screen.getByLabelText("Delete page")).toBeDisabled();
  });
});
