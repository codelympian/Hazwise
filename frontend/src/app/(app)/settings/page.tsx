import type { Metadata } from "next";

import { PageHeader } from "@/components/page-header";
import { SettingsPanels } from "@/components/settings/settings-panels";
import { TeamPanel } from "@/components/settings/team-panel";

export const metadata: Metadata = { title: "Settings" };

export default function SettingsPage() {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <PageHeader
          title="Settings"
          description="Your profile and this deployment's AI provider status. Admins also manage the team here."
        />
        <SettingsPanels />
      </div>
      {/* Renders only for admins. */}
      <TeamPanel />
    </div>
  );
}
