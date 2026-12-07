import type { Metadata } from "next";

import { NewRule } from "@/components/risk/new-rule";

export const metadata: Metadata = { title: "New risk rule" };

export default function NewRulePage() {
  return <NewRule />;
}
