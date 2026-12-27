using System;
using System.Collections.Generic;

namespace KeysCopilot.Midi
{
    internal static class SoundWheelTests
    {
        private static WheelItem Item(string id, string source, bool available = true, bool previewable = true)
        {
            return new WheelItem(id, source, "Piano", "Hint", available, previewable);
        }

        private static SoundWheel Start(string id = "a")
        {
            return new SoundWheel(new[]
            {
                Item("a", "Windows"), Item("d", "Roland"), Item("e", "Live", false),
                Item("b", "Windows"), Item("c", "Windows", true, false), Item("f", "Roland")
            }, id);
        }

        private static void Check(bool condition)
        {
            if (!condition) throw new Exception("Assertion failed");
        }

        private static void EmptyCatalogAndDisappearingInitialSoundAreSafe()
        {
            var blank = new SoundWheel(Array.Empty<WheelItem>(), null);
            blank.Step(1, -1, .2f);
            blank.Stick(1f, 0, .3f);
            blank.Drag(0, 66, .5f);
            Check(blank.At(0) == null && blank.current == null && blank.Preview(1) == null);
            Check(blank.Release(1) == null && Start("missing").Release(1) == null);
        }

        private static void SmallGroupsHaveNoDuplicateCards()
        {
            var wheel = Start("b");
            Check(wheel.index == 1 && wheel.sourceIndex == 0 && wheel.sourceCount == 3);
            Check(wheel.At(-1).id == "a" && wheel.At(0).id == "b" && wheel.At(1).id == "c");
            Check(wheel.At(-2) == null && wheel.At(2) == null);
            wheel.Step(0, 1, .2f);
            Check(wheel.At(-1) == null && wheel.At(0).id == "d" && wheel.At(1).id == "f");
            wheel.Step(0, 1, .4f);
            Check(wheel.At(-1) == null && wheel.At(1) == null && wheel.At(0).id == "e");
        }

        private static void AHalfNotchDoesNotFlicker()
        {
            var wheel = Start();
            wheel.Drag(-10.5f, 0, .20f);
            Check(wheel.fraction == .25f && wheel.current.id == "a");
            for (int i = 0; i < 6; i++)
            {
                wheel.Drag(-21f, 0, .25f + i * .01f);
                Check(wheel.current.id == "b" && wheel.fraction == -.5f);
            }
            wheel.Drag(-63f, 0, .32f);
            Check(wheel.current.id == "c");
            wheel.Drag(0, 0, .35f);
            Check(!wheel.changed && wheel.Release(.5f) == null);
        }

        private static void SwitchingAxesKeepsPerSourcePosition()
        {
            var wheel = Start();
            wheel.Drag(-42, 8, .2f);
            Check(wheel.current.id == "b");
            wheel.Drag(-54, 62, .3f);
            Check(wheel.current.id == "d");
            wheel.Drag(-96, 64, .45f);
            Check(wheel.current.id == "f");
            wheel.Drag(-95, 10, .6f);
            Check(wheel.current.id == "b");
            wheel.Step(0, -1, .7f);
            Check(wheel.current.id == "e");
            wheel.Step(0, -1, .8f);
            Check(wheel.Release(.9f).id == "f");
        }

        private static void UnstableChoicesNeverPreviewAndSettledChoicesPreviewOnce()
        {
            var wheel = Start();
            Check(wheel.Preview(.29f) == null);
            wheel.Drag(-43, 0, .29f);
            Check(wheel.Preview(.56f) == null);
            wheel.Drag(-42, 0, .58f);
            Check(wheel.Preview(.61f).id == "b");
            Check(wheel.Preview(1f) == null);
            wheel.Step(1, 0, 1.1f);
            Check(wheel.Preview(1.5f) == null);
            Check(wheel.Release(1.6f).id == "c" && wheel.Preview(2f) == null);
        }

        private static void PreviewOnlyRowsNeverCommit()
        {
            var wheel = Start();
            wheel.Step(0, -1, .25f);
            Check(!wheel.current.available && wheel.Preview(.6f).id == "e");
            Check(wheel.Release(.7f) == null);
        }

        private static void QuickPressLostCaptureAndRepeatReleaseAreHarmless()
        {
            var quick = Start();
            quick.Drag(-42, 0, .1f);
            Check(quick.Release(.17f) == null);
            var lost = Start();
            lost.Step(1, 0, .21f);
            lost.Cancel();
            Check(!lost.active && lost.Preview(.6f) == null && lost.Release(1) == null);
            var normal = Start();
            normal.Step(1, 0, .2f);
            Check(normal.Release(.3f).id == "b" && normal.Release(.4f) == null);
        }

        private static void SearchDoesNotCommitOrAccidentallyApplyStaleHits()
        {
            var wheel = Start();
            wheel.Drag(-42, 0, .2f);
            wheel.Jump("f", .3f);
            wheel.Drag(-42, 0, .34f);
            Check(wheel.current.id == "f" && wheel.active && wheel.changed);
            wheel.Jump("gone", .4f);
            wheel.Jump("e", .5f);
            Check(wheel.Preview(.61f).id == "f");
            wheel.Jump("a", .7f);
            Check(wheel.Release(.8f) == null);
        }

        private static void StickRequiresDeliberateVerticalFlicks()
        {
            var wheel = Start();
            wheel.Stick(.2f, -.9f, .23f);
            wheel.Stick(.1f, -.4f, .5f);
            wheel.Stick(.2f, -.9f, 1f);
            Check(wheel.current.id == "d");
            wheel.Stick(.1f, 0, 1.1f);
            wheel.Stick(0, -.8f, 1.2f);
            Check(wheel.current.id == "e");
        }

        private static void LargeCatalogAcceleratesAndCanStillStepOneAtATime()
        {
            var items = new List<WheelItem>();
            for (int i = 0; i < 5000; i++) items.Add(Item(i.ToString(), "Live"));
            var wheel = new SoundWheel(items, "4999");
            for (int i = -2; i <= 2; i++) Check(wheel.At(i).id == ((4999 + i) % 5000).ToString());
            wheel.Stick(1, 0, .2f);
            wheel.Stick(1, 0, .3f);
            Check(wheel.index == 0);
            wheel.Stick(1, 0, .5f);
            Check(wheel.index == 1);
            wheel.Stick(1, 0, 2.5f);
            Check(wheel.index > 2);
            int index = wheel.index;
            wheel.Stick(0, 0, 2.55f);
            wheel.Stick(-1, 0, 2.57f);
            Check(wheel.index == index - 1);
        }

        private static int Main()
        {
            Action[] checks =
            {
                EmptyCatalogAndDisappearingInitialSoundAreSafe,
                SmallGroupsHaveNoDuplicateCards,
                AHalfNotchDoesNotFlicker,
                SwitchingAxesKeepsPerSourcePosition,
                UnstableChoicesNeverPreviewAndSettledChoicesPreviewOnce,
                PreviewOnlyRowsNeverCommit,
                QuickPressLostCaptureAndRepeatReleaseAreHarmless,
                SearchDoesNotCommitOrAccidentallyApplyStaleHits,
                StickRequiresDeliberateVerticalFlicks,
                LargeCatalogAcceleratesAndCanStillStepOneAtATime
            };
            foreach (var check in checks)
            {
                Console.WriteLine(check.Method.Name);
                check();
            }
            Console.WriteLine($"{checks.Length} checks passed.");
            return 0;
        }
    }
}
