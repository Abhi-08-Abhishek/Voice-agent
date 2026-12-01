import { ClerkProvider } from "@clerk/nextjs";
import { AuthProvider } from "@/components/AuthProvider";
import { StoreProvider } from "@/store/StoreProvider";

export default function AuthenticatedAppLayout({ children }: { children: React.ReactNode }) {
  return (
    <ClerkProvider>
      <StoreProvider>
        <AuthProvider>{children}</AuthProvider>
      </StoreProvider>
    </ClerkProvider>
  );
}
