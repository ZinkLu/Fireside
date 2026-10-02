import { createClient, type FiresideClient } from "@fireside/api-client";
import { createContext, useContext } from "react";

const base = (import.meta.env.VITE_API_BASE as string | undefined) ?? "/api/v1";
export const authorClient = createClient({ baseUrl: base });

export const ClientContext = createContext<FiresideClient>(authorClient);

export const useClient = () => useContext(ClientContext);
