import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.StringJoiner;

final class Meter {
    record Event(int id, int sequence, long receivedMs, String payload) {}
    record Review(String version, char status) {
        boolean graded() { return status == '+' || status == '-'; }
    }
    record Run(String id, String board, String firmware, int expected, int minimum,
               Review original, List<Review> reviews, List<Event> log) {
        static Run parse(String data) {
            String[] f = data.split(",", -1);
            var reviews = new ArrayList<Review>();
            for (String s : f[6].split("/")) {
                if (!s.isEmpty()) reviews.add(new Review(s.substring(1), s.charAt(0)));
            }
            var log = new ArrayList<Event>();
            for (String s : f[7].split("/")) {
                if (s.isEmpty()) continue;
                String[] e = s.split("-");
                log.add(new Event(Integer.parseInt(e[0]), Integer.parseInt(e[1]),
                                  Long.parseLong(e[2]), e[3]));
            }
            return new Run(f[0], f[1], f[2], Integer.parseInt(f[3]), Integer.parseInt(f[4]),
                           new Review("v1", f[5].charAt(0)), reviews, log);
        }

        Review find(String version) {
            if (original.version.equals(version)) return original;
            for (Review review : reviews) if (review.version.equals(version)) return review;
            return null;
        }
    }

    record Pulse(int packets, int retries, int late) {}
    record Badge(int shown, boolean ready) {}

    // One bit per policy. Reverting a caller leaves its dependencies at their own revisions.
    private final boolean first;
    private final int countRev, badgeRev, demoRev, releaseRev;

    Meter(int history, int revision, int stale) {
        first = history == 0;
        countRev = revision - (stale & 1);
        badgeRev = revision - ((stale >> 1) & 1);
        demoRev = revision - ((stale >> 2) & 1);
        releaseRev = revision - ((stale >> 3) & 1);
    }

    private boolean countLateSequences(Run run) {
        boolean green = run.firmware.equals("green");
        boolean x = run.board.equals("X"), y = run.board.equals("Y");
        return switch (countRev) {
            case 1 -> first ? x : green;
            case 2 -> first ? x : y && green;
            case 3 -> first ? x || green : y && green;
            case 4 -> !first && y;
            case 5 -> (first ? x : y) && run.firmware.equals("blue");
            default -> false;
        };
    }

    Pulse pulse(Run run) {
        var events = new HashMap<Integer, Event>();
        var onTime = new HashMap<Integer, String>();
        var lateSequences = new HashSet<Integer>();
        int retries = 0, late = 0;
        for (Event event : run.log) {
            Event prior = events.putIfAbsent(event.id, event);
            if (prior != null) {
                if (!prior.equals(event)) return new Pulse(-1, -1, -1);
                continue;
            }
            if (event.receivedMs > 100) {
                lateSequences.add(event.sequence);
                late++;
                continue;
            }
            String payload = onTime.putIfAbsent(event.sequence, event.payload);
            if (payload == null) continue;
            if (!payload.equals(event.payload)) return new Pulse(-1, -1, -1);
            retries++;
        }
        if (countLateSequences(run)) {
            lateSequences.removeAll(onTime.keySet());
            late = lateSequences.size();
        }
        return new Pulse(onTime.size(), retries, late);
    }

    Badge badge(Run run, int cutoff) {
        Pulse p = pulse(run);
        if (p.packets < 0) return new Badge(-1, false);
        boolean blue = run.firmware.equals("blue");
        int limit = Integer.MAX_VALUE;
        if (first && blue) {
            if (badgeRev == 2 || badgeRev == 3) limit = 1;
            if (badgeRev >= 4 && !run.board.equals("X")) limit = 5 - badgeRev;
        } else if (!first && run.board.equals("Y")) {
            if (badgeRev == 2 || badgeRev == 3) limit = 1;
            if (badgeRev == 4 && !blue) limit = 0;
        }
        // Rounding belongs to the display. Release uses the exact ratio.
        int display = (int) ((100L * p.packets + run.expected / 2) / run.expected);
        boolean ready = 100L * p.packets >= (long) cutoff * run.expected;
        return new Badge(display, ready && (first ? p.retries : p.late) <= limit);
    }

    boolean demo(Run run, String version) {
        if (!run.original.graded()) return false;
        Review exact = run.find(version);
        if (exact != null) return exact.status == '+';

        boolean green = run.firmware.equals("green");
        boolean blue = run.firmware.equals("blue");
        boolean fallback = switch (demoRev) {
            case 1 -> first ? run.board.equals("X") : green;
            case 2 -> first ? run.board.equals("X") && blue : green;
            case 4, 5 -> (first ? green : run.board.equals("Y") && blue)
                         && (demoRev == 4 || version.equals("stage"));
            default -> false;
        };
        if (!fallback) return false;
        int n = run.reviews.size();
        for (int i = 0; i < n; i++) {
            Review review = run.reviews.get(first ? n - 1 - i : i);
            if (review.graded()) return review.status == '+';
        }
        return false;
    }

    boolean release(Run run, String version) {
        if (run.original.status != '+') return false;
        boolean blue = run.firmware.equals("blue"), green = run.firmware.equals("green");
        boolean y = run.board.equals("Y");
        boolean recheck = switch (releaseRev) {
            case 2 -> first ? run.board.equals("X") : green;
            case 3 -> first ? run.board.equals("X") && !blue : y;
            case 4 -> first && run.board.equals("X") && !blue;
            case 5 -> first ? run.board.equals("X") && !blue : y && green;
            default -> false;
        };
        if (recheck) {
            Review review = run.find(version);
            if (review == null || review.status != '+') return false;
        }
        boolean live = releaseRev == 5 && (first ? blue : green && !y);
        return !live || badge(run, run.minimum).ready;
    }

    String ledger(List<Run> runs, String firmware, String version) {
        var seen = new HashSet<String>();
        int passed = 0, graded = 0, demos = 0, ships = 0;
        for (Run run : runs) {
            if (!firmware.equals(run.firmware) || !seen.add(run.id)) continue;
            if (!run.original.graded()) continue;
            graded++;
            if (run.original.status == '+') passed++;
            if (demo(run, version)) demos++;
            if (release(run, version)) ships++;
        }
        return passed + "," + graded + "," + demos + "," + ships;
    }

    String query(String operation, String arg, Run run) {
        return switch (operation) {
            case "A" -> {
                Pulse p = pulse(run);
                yield p.packets + "," + p.retries + "," + p.late;
            }
            case "B" -> {
                Badge b = badge(run, Integer.parseInt(arg));
                yield b.shown + "," + b.ready;
            }
            case "C" -> Boolean.toString(demo(run, arg));
            case "D" -> Boolean.toString(release(run, arg));
            default -> throw new IllegalArgumentException(operation);
        };
    }

    public static void main(String[] args) throws IOException {
        var reader = new BufferedReader(new InputStreamReader(System.in));
        for (String line; (line = reader.readLine()) != null;) {
            String[] fields = line.split(" ");
            boolean ledger = fields[0].equals("E");
            var rows = new ArrayList<Run>();
            for (int i = ledger ? 3 : 2; i < fields.length; i++) rows.add(Run.parse(fields[i]));
            var outputs = new StringJoiner(" ");
            for (int h = 0; h < 2; h++) {
                for (int revision = 1; revision <= 5; revision++) {
                    for (int mask = 0; mask < 16; mask++) {
                        Meter meter = new Meter(h, revision, mask);
                        outputs.add(ledger ? meter.ledger(rows, fields[2], fields[1])
                                           : meter.query(fields[0], fields[1], rows.get(0)));
                    }
                }
            }
            System.out.println(outputs);
        }
    }
}
