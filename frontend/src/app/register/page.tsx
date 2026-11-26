"use client";

import React from "react";
import { SignUp } from "@clerk/nextjs";

export default function RegisterPage() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-white px-4 py-8">
      <SignUp routing="hash" />
    </div>
  );
}
