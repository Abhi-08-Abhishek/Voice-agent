import { redirect } from "next/navigation";

export default function TrunksRedirect() {
  redirect("/settings?tab=trunks");
}
