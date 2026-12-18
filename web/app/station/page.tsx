import type { Metadata } from "next";
import { ClientApp } from "../../src/ClientApp";

export const metadata: Metadata = { title: "Station tonight" };

export default function Page() {
  return <ClientApp view="station" />;
}
