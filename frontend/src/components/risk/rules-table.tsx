import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Rule } from "@/lib/risk";

import { RiskLevelBadge } from "./risk-level-badge";

export function RuleStatusBadge({ active }: { active: boolean }) {
  return active ? (
    <Badge variant="outline" className="border-success/30 text-success">
      Active
    </Badge>
  ) : (
    <Badge variant="outline" className="text-muted-foreground">
      Switched off
    </Badge>
  );
}

export function RulesTable({ rules }: { rules: Rule[] }) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Rule</TableHead>
          <TableHead>Hazard</TableHead>
          <TableHead className="text-right">
            <abbr title="Severity × likelihood" className="no-underline">
              S × L
            </abbr>
          </TableHead>
          <TableHead>Level</TableHead>
          <TableHead>Status</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rules.length === 0 ? (
          <TableRow>
            <TableCell colSpan={5} className="py-10 text-center text-muted-foreground">
              No rules match.
            </TableCell>
          </TableRow>
        ) : (
          rules.map((rule) => (
            <TableRow key={rule.id} className={rule.is_active ? undefined : "text-muted-foreground"}>
              <TableCell className="whitespace-normal">
                <Link href={`/risk-rules/${rule.id}`} className="font-medium hover:underline">
                  {rule.name}
                </Link>
                <span className="block font-mono text-xs text-muted-foreground">{rule.code}</span>
              </TableCell>
              <TableCell className="whitespace-normal">{rule.hazard.name}</TableCell>
              <TableCell className="text-right font-mono">
                {rule.base_severity} × {rule.base_likelihood} = {rule.base_score}
              </TableCell>
              <TableCell>
                <RiskLevelBadge level={rule.base_level} />
              </TableCell>
              <TableCell>
                <RuleStatusBadge active={rule.is_active} />
              </TableCell>
            </TableRow>
          ))
        )}
      </TableBody>
    </Table>
  );
}
