// SPDX-License-Identifier: MIT
// Records where the debuggable companion throws, without ever stopping it.
//
// jdb's `catch` always requests SUSPEND_ALL: every throw (caught ones included) freezes
// the companion until jdb answers `cont`. One event lost between the agent and jdb left
// the orbit-bulk worker parked at a throw site for good, and every later library,
// download and sync request queued behind it (parity cascade after sleep-cover-pool).
// This watcher asks for SUSPEND_NONE, so a thread is never held by the trace.
//
// Usage: java ExceptionTrace.java PORT   (stdin "exit" detaches)
// Output keeps jdb's event line, which parity.exception_event parses.
import com.sun.jdi.Bootstrap;
import com.sun.jdi.Location;
import com.sun.jdi.VirtualMachine;
import com.sun.jdi.connect.AttachingConnector;
import com.sun.jdi.connect.Connector;
import com.sun.jdi.event.Event;
import com.sun.jdi.event.EventSet;
import com.sun.jdi.event.ExceptionEvent;
import com.sun.jdi.event.VMDisconnectEvent;
import com.sun.jdi.request.EventRequest;
import com.sun.jdi.request.ExceptionRequest;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.util.Map;

public class ExceptionTrace {
    public static void main(String[] args) throws Exception {
        AttachingConnector socket = Bootstrap.virtualMachineManager().attachingConnectors().stream()
            .filter(c -> c.name().equals("com.sun.jdi.SocketAttach")).findFirst().orElseThrow();
        Map<String, Connector.Argument> a = socket.defaultArguments();
        a.get("hostname").setValue("127.0.0.1");
        a.get("port").setValue(args[0]);
        VirtualMachine vm = socket.attach(a);
        ExceptionRequest request = vm.eventRequestManager().createExceptionRequest(null, true, true);
        request.setSuspendPolicy(EventRequest.SUSPEND_NONE);
        request.enable();
        System.out.println("Set all java.lang.Throwable");
        System.out.flush();
        Thread stdin = new Thread(() -> {
            try (BufferedReader in = new BufferedReader(new InputStreamReader(System.in))) {
                for (String line; (line = in.readLine()) != null; ) if (line.trim().equals("exit")) break;
            } catch (Exception ignored) { }
            try { vm.dispose(); } catch (Exception ignored) { }
            System.exit(0);
        });
        stdin.setDaemon(true);
        stdin.start();
        while (true) {
            EventSet events;
            try { events = vm.eventQueue().remove(); } catch (Exception e) { return; }
            for (Event event : events) {
                if (event instanceof VMDisconnectEvent) return;
                if (event instanceof ExceptionEvent) System.out.println(line((ExceptionEvent) event));
            }
            System.out.flush();
            events.resume(); // A no-op under SUSPEND_NONE; kept so no policy change can strand a thread.
        }
    }

    static String where(Location l) {
        return l.declaringType().name() + "." + l.method().name() + "(), line=" + l.lineNumber() + " bci=" + l.codeIndex();
    }

    // jdb's format; the thread is named "-": parity keeps thread names out of evidence anyway.
    static String line(ExceptionEvent e) {
        Location caught = e.catchLocation();
        return "Exception occurred: " + e.exception().referenceType().name() + " ("
            + (caught == null ? "uncaught" : "to be caught at: " + where(caught)) + ")\"thread=-\", " + where(e.location());
    }
}
