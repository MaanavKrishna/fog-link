import type { Metadata } from "next";
import { ClientApp } from "../../src/ClientApp";

export const metadata: Metadata = { title: "Pick a flight | Fog Link" };

export default function Page() {
  return <ClientApp view="plan" />;
}
