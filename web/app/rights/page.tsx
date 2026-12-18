import type { Metadata } from "next";
import { ClientApp } from "../../src/ClientApp";

export const metadata: Metadata = { title: "Your rights | Fog Link" };

export default function Page() {
  return <ClientApp view="rights" />;
}
