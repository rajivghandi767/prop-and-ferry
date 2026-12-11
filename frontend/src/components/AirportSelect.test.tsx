import { render, screen, fireEvent } from "@testing-library/react";
import { describe, test, expect, vi, beforeEach } from "vitest";
import { AirportSelect } from "./AirportSelect";
import * as api from "../utils/api";

describe("AirportSelect Component", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  test("renders label and placeholder correctly", () => {
    vi.spyOn(api, "fetchLocations").mockResolvedValue([]);
    const mockOnChange = vi.fn();
    render(
      <AirportSelect
        label="Departure"
        value=""
        onChange={mockOnChange}
        placeholder="Enter airport"
      />,
    );
    expect(screen.getByText("Departure")).toBeDefined();
    expect(screen.getByPlaceholderText("Enter airport")).toBeDefined();
  });

  test("calls onChange with uppercase value when typing", () => {
    vi.spyOn(api, "fetchLocations").mockResolvedValue([]);
    const mockOnChange = vi.fn();
    render(
      <AirportSelect label="Departure" value="" onChange={mockOnChange} />,
    );
    const input = screen.getByRole("textbox");
    fireEvent.change(input, { target: { value: "jfk" } });
    expect(mockOnChange).toHaveBeenCalledWith("JFK");
  });

  test("renders server-provided transport_badge instead of inferring from has_children", async () => {
    vi.spyOn(api, "fetchLocations").mockResolvedValue([
      {
        id: 1,
        code: "NYC",
        name: "New York Metro",
        city: "New York",
        location_type: "APT",
        has_children: true,
        transport_badge: "AIR",
      },
    ]);

    render(
      <AirportSelect label="From" value="NYC" onChange={vi.fn()} />,
    );
    const input = screen.getByRole("textbox");
    fireEvent.focus(input);

    expect(await screen.findByText("New York Metro")).toBeDefined();
    expect(screen.getByText("AIR")).toBeDefined();
    expect(screen.queryByText("AIR / FERRY")).toBeNull();
  });
});
