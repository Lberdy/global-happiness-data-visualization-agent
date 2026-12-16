import type { Metadata } from "next";

import Explorer from "@/components/Explorer";

export const metadata: Metadata = {
  title: "Explorateur — L’Indice",
  description:
    "Dix graphiques interactifs pour explorer le bonheur mondial 2019–2025 : filtrez par période, région et pays, comparez les trajectoires et l’anatomie du score.",
};

export default function ExplorerPage() {
  return <Explorer />;
}
