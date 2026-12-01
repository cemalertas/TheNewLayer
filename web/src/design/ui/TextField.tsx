import { TextField as AriaTextField, Input, Label, Text } from "react-aria-components";
import { cx } from "./cx";

interface TextFieldProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  description?: string;
  type?: "text" | "search" | "email" | "url";
  /** `wide` for a field that takes a pasted address or a sentence. */
  width?: "regular" | "wide";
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
  width = "regular",
  isDisabled,
}: TextFieldProps) {
  return (
    <AriaTextField
      value={value}
      onChange={onChange}
      type={type}
      isDisabled={isDisabled}
      className={cx("flex flex-col gap-1", width === "wide" && "w-160 max-w-full")}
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
