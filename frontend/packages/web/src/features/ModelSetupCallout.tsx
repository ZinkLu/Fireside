// glossary-exception: First-run onboarding callout links to model settings.
import { Icon } from "@fireside/ui";
import { Link } from "react-router";
import { useProviders } from "../entities/settings/settings";
import { isProviderConfigured } from "../entities/settings/providerFormat";
import { globalSettingsPath } from "../shared/modules";

/** Subtle one-line prompt under the home hero when no model service has been configured yet. */
export function ModelSetupCallout() {
  const providers = useProviders();

  if (!providers.isSuccess || providers.data.some(isProviderConfigured)) return null;

  return (
    <Link className="hearth-setup-hint" to={globalSettingsPath("services")}>
      <Icon name="flame" size={15} />
      <span>炉火未生：配置模型后 AI 才能主持 →</span>
    </Link>
  );
}
