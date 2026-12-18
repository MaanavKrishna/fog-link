import type { Metadata } from "next";
import { ClientApp } from "../../src/ClientApp";

export const metadata: Metadata = { title: "How it works" };

export default function Page() {
  return <ClientApp view="how" />;
}
