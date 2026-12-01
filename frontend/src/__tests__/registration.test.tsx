import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LoginPage } from "@/pages/LoginPage";

const mocks = vi.hoisted(() => ({ login: vi.fn(), register: vi.fn() }));

vi.mock("@/app/auth", () => ({
  useAuth: () => ({ state: { status: "anonymous", user: null }, login: mocks.login, register: mocks.register }),
}));
vi.mock("@/hooks/useHealth", () => ({ useHealth: () => ({ isError: false, data: null }) }));
vi.mock("@/layouts/AppShell", () => ({ DemoBanner: () => null }));

afterEach(() => vi.clearAllMocks());

async function completeBasicRegistration(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole("button", { name: /create your starting profile/i }));
  await user.type(screen.getByLabelText("Full name"), "A Citizen");
  await user.type(screen.getByLabelText("Email address"), "citizen@example.com");
  await user.type(screen.getByLabelText("Password"), "a-secure-password-123");
  await user.click(screen.getByRole("button", { name: /continue to your profile/i }));
  await user.type(screen.getByLabelText("Current age"), "31");
  await user.type(screen.getByLabelText("State or Union Territory of residence"), "Maharashtra");
  await user.type(screen.getByLabelText(/Annual household income/), "240000");
  await user.click(screen.getByRole("button", { name: "Continue" }));
  await user.click(screen.getByRole("checkbox"));
  await user.click(screen.getByRole("button", { name: /create account and starting profile/i }));
}

describe("citizen onboarding", () => {
  it("creates an account and a first profile snapshot from required baseline details", async () => {
    mocks.register.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<MemoryRouter><LoginPage /></MemoryRouter>);

    await completeBasicRegistration(user);

    await waitFor(() => expect(mocks.register).toHaveBeenCalledWith({
      email: "citizen@example.com",
      password: "a-secure-password-123",
      display_name: "A Citizen",
      attributes: { age: 31, state_of_residence: "Maharashtra", annual_household_income: 240000 },
    }));
    expect(mocks.login).not.toHaveBeenCalled();
  });

  it("does not advance past basic circumstances until age/date, state and an income response are supplied", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><LoginPage /></MemoryRouter>);
    await user.click(screen.getByRole("button", { name: /create your starting profile/i }));
    await user.type(screen.getByLabelText("Full name"), "A Citizen");
    await user.type(screen.getByLabelText("Email address"), "citizen@example.com");
    await user.type(screen.getByLabelText("Password"), "a-secure-password-123");
    await user.click(screen.getByRole("button", { name: /continue to your profile/i }));
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/date of birth or current age/i);
    expect(screen.queryByText("Additional details")).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("Current age (if date of birth is not provided)"), "31");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/State or Union Territory/i);
  });

  it("prefers date of birth to a manually entered age so age can be derived over time", async () => {
    mocks.register.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<MemoryRouter><LoginPage /></MemoryRouter>);
    await user.click(screen.getByRole("button", { name: /create your starting profile/i }));
    await user.type(screen.getByLabelText("Full name"), "A Citizen");
    await user.type(screen.getByLabelText("Email address"), "citizen@example.com");
    await user.type(screen.getByLabelText("Password"), "a-secure-password-123");
    await user.click(screen.getByRole("button", { name: /continue to your profile/i }));
    fireEvent.change(screen.getByLabelText("Date of birth (or enter current age below)"), { target: { value: "1995-04-20" } });
    await user.type(screen.getByLabelText("State or Union Territory of residence *"), "Maharashtra");
    await user.click(screen.getByRole("checkbox", { name: /I don.t know \/ prefer not to say/i }));
    await user.click(screen.getByRole("button", { name: "Continue" }));
    await user.click(screen.getByRole("checkbox"));
    await user.click(screen.getByRole("button", { name: /create account and starting profile/i }));
    await waitFor(() => expect(mocks.register).toHaveBeenCalledWith(expect.objectContaining({
      attributes: { date_of_birth: "1995-04-20" },
    })));
  });

  it("shows backend validation errors without losing the onboarding form", async () => {
    mocks.register.mockRejectedValue(new Error("Profile attributes are invalid"));
    const user = userEvent.setup();
    render(<MemoryRouter><LoginPage /></MemoryRouter>);
    await completeBasicRegistration(user);
    expect(await screen.findByRole("alert")).toHaveTextContent("Profile attributes are invalid");
    expect(screen.getByText("Additional details")).toBeInTheDocument();
  });
});
