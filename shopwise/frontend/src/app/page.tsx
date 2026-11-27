import LandingStory from "@/components/LandingStory";
import ScrollVideoHero from "@/components/ScrollVideoHero";

// The landing page is the animated story only. The shop lives at /shop, the dashboard at /me.
export default function Home() {
  return (
    <>
      <ScrollVideoHero nextId="story" />
      <LandingStory ctaHref="/shop" />
    </>
  );
}
