import { useContext, createContext } from "react";

type AriaInvalid = boolean | "true" | "false" | "grammar" | "spelling";

/**
 * What a `Field` hands to the control inside it: the ids of its hint and error, and whether it has an error.
 * Controls merge these into their own `aria-describedby` / `aria-invalid`, so pages never wire them by hand.
 * Outside a Field the context is empty; a `group` Field keeps the description on the group element.
 */
export interface FieldAria {
  describedBy?: string;
  invalid: boolean;
}

/** Aria attributes a control spreads onto itself, merged from the surrounding Field. */
export interface FieldAriaAttributes {
  "aria-describedby"?: string;
  "aria-invalid"?: AriaInvalid;
}

export const FieldContext = createContext<FieldAria>({ invalid: false });

/** The control's own description and invalid state merged with those of the surrounding Field. */
export function useFieldAria(describedBy?: string, invalid?: AriaInvalid): FieldAriaAttributes {
  const field = useContext(FieldContext);
  const ids = [describedBy, field.describedBy].filter((id) => id !== undefined && id !== "").join(" ");

  return { "aria-describedby": ids || undefined, "aria-invalid": field.invalid ? true : invalid };
}
