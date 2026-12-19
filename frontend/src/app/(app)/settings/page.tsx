import type { Metadata } from "next";

import { PageHeader } from "@/components/page-header";
import { ChangePasswordCard } from "@/components/settings/change-password-card";
import { SettingsPanels } from "@/components/settings/settings-panels";
import { TeamPanel } from "@/components/settings/team-panel";

export const metadata: Metadata = { title: "Settings" };

export default function SettingsPage() {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <PageHeader
          title="Settings"
          description="Your profile, your password and your preferences. Admins also see the AI provider and manage the team here."
        />
        <SettingsPanels />
      </div>
      <ChangePasswordCard />
      {/* Renders only for admins. */}
      <TeamPanel />
    </div>
  );
}
