import { AppShell } from "@/components/layout/AppShell";
import { MemoryReviewPanel } from "@/features/memory/MemoryReviewPanel";
import { ProfileNavigation } from "@/features/profile/ProfileNavigation";

export default function MemoryPage() {
  return (
    <AppShell>
      <div className="profile-workspace">
        <ProfileNavigation />
        <div className="memory-page">
          <MemoryReviewPanel />
        </div>
      </div>
    </AppShell>
  );
}
