import {
  Button as AriaButton,
  Select as AriaSelect,
  Label,
  ListBox,
  ListBoxItem,
  Popover,
  SelectValue,
} from "react-aria-components";

interface SelectProps {
  label: string;
  options: ReadonlyArray<{ id: string; label: string }>;
  /** The chosen option's id, or `null` for none. */
  value: string | null;
  onChange: (id: string | null) => void;
  placeholder?: string;
  isDisabled?: boolean;
}

/** A labelled single choice from a short list. */
export function Select({ label, options, value, onChange, placeholder, isDisabled }: SelectProps) {
  return (
    <AriaSelect
      selectedKey={value}
      onSelectionChange={(key) => onChange(key === null ? null : String(key))}
      placeholder={placeholder}
      isDisabled={isDisabled}
      className="flex flex-col gap-1"
    >
      <Label className="text-xs text-muted">{label}</Label>
      <AriaButton className="flex h-(--tnl-control-height) min-w-40 cursor-default items-center justify-between gap-2 rounded-sm border border-border bg-surface px-2 text-sm text-text data-disabled:opacity-50">
        <SelectValue className="truncate data-placeholder:text-muted" />
        <span aria-hidden="true" className="text-muted">
          ▾
        </span>
      </AriaButton>
      <Popover className="min-w-(--trigger-width) rounded-sm border border-border bg-surface shadow-lg">
        <ListBox className="max-h-80 overflow-auto p-1 outline-none">
          {options.map((option) => (
            <ListBoxItem
              key={option.id}
              id={option.id}
              textValue={option.label}
              className="cursor-default rounded-sm px-2 py-1 text-sm text-text outline-none data-focused:bg-raised data-selected:font-semibold"
            >
              {option.label}
            </ListBoxItem>
          ))}
        </ListBox>
      </Popover>
    </AriaSelect>
  );
}
