import type { Metadata } from "next";

import { RuleDetail } from "@/components/risk/rule-detail";

export const metadata: Metadata = { title: "Risk rule" };

export default async function RulePage({ params }: PageProps<"/risk-rules/[id]">) {
  const { id } = await params;
  return <RuleDetail id={id} />;
}
