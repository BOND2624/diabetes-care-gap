import { render, screen } from "@testing-library/react";
import { FormField } from "./FormField";

describe("FormField", () => {
  it("links the label to the input", () => {
    render(<FormField label="Email">{(props) => <input {...props} />}</FormField>);

    expect(screen.getByLabelText("Email")).toBeInTheDocument();
  });

  it("marks the input invalid and links it to the error text", () => {
    render(
      <FormField label="Email" error="Enter a valid email address.">
        {(props) => <input {...props} />}
      </FormField>,
    );

    const input = screen.getByLabelText("Email");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAccessibleDescription("Enter a valid email address.");
  });

  it("links the hint, and the error after it, to the input", () => {
    render(
      <FormField label="New password" hint="At least 10 characters." error="Too short.">
        {(props) => <input {...props} />}
      </FormField>,
    );

    expect(screen.getByLabelText("New password")).toHaveAccessibleDescription("At least 10 characters. Too short.");
  });

  it("is valid and has no description when there is no error or hint", () => {
    render(<FormField label="Name">{(props) => <input {...props} />}</FormField>);

    const input = screen.getByLabelText("Name");
    expect(input).toHaveAttribute("aria-invalid", "false");
    expect(input).not.toHaveAttribute("aria-describedby");
  });

  it("gives two fields different ids", () => {
    render(
      <>
        <FormField label="First">{(props) => <input {...props} />}</FormField>
        <FormField label="Second">{(props) => <input {...props} />}</FormField>
      </>,
    );

    expect(screen.getByLabelText("First").id).not.toBe(screen.getByLabelText("Second").id);
  });
});
