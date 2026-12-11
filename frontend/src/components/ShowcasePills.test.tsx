import { render, fireEvent } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import { ShowcasePills } from "./ShowcasePills";
import type { ShowcaseCorridor } from "../types";

const SAMPLE_CORRIDORS: ShowcaseCorridor[] = [
  {
    id: "nyc-dom",
    origin: "NYC",
    destination: "DOM",
    title: "🗽 New York → Dominica",
    badge: "Nonstop or Stitched",
  },
  {
    id: "mia-dom",
    origin: "MIA",
    destination: "DOM",
    title: "🏖️ Miami → Dominica",
    badge: "Direct / Feeder",
  },
  {
    id: "par-dom",
    origin: "PAR",
    destination: "DOM",
    title: "🥐 Paris → Dominica",
    badge: "Flight + Ferry",
  },
  {
    id: "lon-dom",
    origin: "LON",
    destination: "DOM",
    title: "🇬🇧 London → Dominica",
    badge: "Stitched Flight",
  },
];

describe("ShowcasePills Component", () => {
  it("renders all server-provided showcase corridors", () => {
    const handleSelect = vi.fn();
    const { getByText } = render(
      <ShowcasePills corridors={SAMPLE_CORRIDORS} onSelectRoute={handleSelect} />,
    );

    expect(getByText(/New York → Dominica/)).toBeDefined();
    expect(getByText(/Miami → Dominica/)).toBeDefined();
    expect(getByText(/Paris → Dominica/)).toBeDefined();
    expect(getByText(/London → Dominica/)).toBeDefined();
  });

  it("calls onSelectRoute with correct origin and destination when clicked", () => {
    const handleSelect = vi.fn();
    const { getByText } = render(
      <ShowcasePills corridors={SAMPLE_CORRIDORS} onSelectRoute={handleSelect} />,
    );

    const nycButton = getByText(/New York → Dominica/).closest("button");
    expect(nycButton).not.toBeNull();
    if (nycButton) fireEvent.click(nycButton);

    expect(handleSelect).toHaveBeenCalledWith("NYC", "DOM");

    const parButton = getByText(/Paris → Dominica/).closest("button");
    expect(parButton).not.toBeNull();
    if (parButton) fireEvent.click(parButton);

    expect(handleSelect).toHaveBeenCalledWith("PAR", "DOM");
  });
});
