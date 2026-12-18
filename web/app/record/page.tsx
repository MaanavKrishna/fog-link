import type { Metadata } from "next";
import { ClientApp } from "../../src/ClientApp";

export const metadata: Metadata = { title: "Track record" };

export default function Page() {
  return <ClientApp view="record" />;
}
