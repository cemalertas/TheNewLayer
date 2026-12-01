import { TextField as AriaTextField, Input, Label, Text } from "react-aria-components";

interface TextFieldProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  description?: string;
  type?: "text" | "search" | "email" | "url";
  isDisabled?: boolean;
}

/** A labelled single-line text input. */
export function TextField({
  label,
  value,
  onChange,
  placeholder,
  description,
  type = "text",
  isDisabled,
}: TextFieldProps) {
  return (
    <AriaTextField
      value={value}
      onChange={onChange}
      type={type}
      isDisabled={isDisabled}
      className="flex flex-col gap-1"
    >
      <Label className="text-xs text-muted">{label}</Label>
      <Input
        placeholder={placeholder}
        className="h-(--tnl-control-height) rounded-sm border border-border bg-surface px-2 text-sm text-text placeholder:text-muted data-disabled:opacity-50"
      />
      {description ? (
        <Text slot="description" className="text-xs text-muted">
          {description}
        </Text>
      ) : null}
    </AriaTextField>
  );
}
