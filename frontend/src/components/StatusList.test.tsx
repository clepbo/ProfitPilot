import { render, screen } from "@testing-library/react";
import { StatusList } from "./StatusList";

describe("StatusList", () => {
  it("shows each dependency and the overall state", () => {
    render(
      <StatusList readiness={{ status: "degraded", checks: { database: true, redis: false } }} />,
    );
    expect(screen.getByText("Some services are unavailable")).toBeInTheDocument();
    expect(screen.getByText("database").nextSibling).toHaveTextContent("Up");
    expect(screen.getByText("redis").nextSibling).toHaveTextContent("Down");
  });
});
