#if !DEBUG
using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Pipes;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

/// <summary>
/// Adom: the release build's connection. A named pipe "&lt;name&gt;.&lt;pid&gt;" that only the same Windows user can open.
/// One request per connection: the client sends "run &lt;Command&gt; &lt;A=1|B=2&gt;", gets lines back, and "\u0004&lt;exit code&gt;" ends the reply.
/// Commands run on Altium's UI thread, one at a time: a command that arrives while another is open is refused, never queued.
/// </summary>
internal sealed class CommandPipe
{
    internal const string Busy = "BUSY: Altium is still running an earlier command.";
    private const int MaxRequest = 64 * 1024;
    private readonly string _name;
    private readonly Control _ui;                       // a hidden window: BeginInvoke reaches Altium's UI thread through it
    private readonly Func<string, string, Action<string>, string> _run;
    private bool _running;                              // UI thread only

    /// <summary>Create on Altium's UI thread.</summary>
    public CommandPipe(string name, Func<string, string, Action<string>, string> run)
    {
        _name = name + "." + Environment.ProcessId;
        _run = run;
        _ui = new Control();
        _ = _ui.Handle;
        Task.Run(Accept);
    }

    private async Task Accept()
    {
        for (var failures = 0; ;)
        {
            NamedPipeServerStream server = null;
            try
            {
                server = new NamedPipeServerStream(_name, PipeDirection.InOut, NamedPipeServerStream.MaxAllowedServerInstances,
                    PipeTransmissionMode.Byte, PipeOptions.Asynchronous | PipeOptions.CurrentUserOnly);
                await server.WaitForConnectionAsync().ConfigureAwait(false);
                failures = 0;
                var connected = server;
                _ = Task.Run(() => Serve(connected));
            }
            catch (Exception)
            {
                server?.Dispose();
                await Task.Delay(TimeSpan.FromSeconds(Math.Min(30, 1 << Math.Min(failures++, 5)))).ConfigureAwait(false);
            }
        }
    }

    private async Task Serve(NamedPipeServerStream pipe)
    {
        using (pipe)
        {
            var reply = new StringBuilder();
            var code = 1;
            try
            {
                var line = await ReadLine(pipe).ConfigureAwait(false);
                code = await OnUi(line, reply).ConfigureAwait(false);
            }
            catch (Exception ex) { reply.Append("ERROR: ").Append(ex.Message).Append('\n'); }
            try
            {
                var bytes = new UTF8Encoding(false).GetBytes(reply.Append('\u0004').Append(code).Append('\n').ToString());
                await pipe.WriteAsync(bytes, 0, bytes.Length).ConfigureAwait(false);
                pipe.WaitForPipeDrain();
            }
            catch (IOException) { /* the client went away */ }
        }
    }

    private static async Task<string> ReadLine(Stream pipe)
    {
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        var buffer = new byte[4096];
        var all = new MemoryStream();
        while (true)
        {
            var n = await pipe.ReadAsync(buffer, 0, buffer.Length, limit.Token).ConfigureAwait(false);
            if (n == 0) throw new IOException("The request ended early.");
            var end = Array.IndexOf(buffer, (byte)'\n', 0, n);
            all.Write(buffer, 0, end < 0 ? n : end);
            if (all.Length > MaxRequest) throw new IOException("The request is too long.");
            if (end >= 0) return Encoding.UTF8.GetString(all.ToArray()).Trim();
        }
    }

    private Task<int> OnUi(string line, StringBuilder reply)
    {
        var done = new TaskCompletionSource<int>(TaskCreationOptions.RunContinuationsAsynchronously);
        _ui.BeginInvoke(new Action(() =>
        {
            if (_running) { reply.Append(Busy).Append('\n'); done.SetResult(1); return; }
            _running = true;
            var open = true;                            // a late log call must not touch a reply that was already sent
            try
            {
                var words = line.Split(new[] { ' ' }, 3);
                if (words[0] != "run" || words.Length < 2) throw new ArgumentException("Expected: run <Command> <parameters>");
                var result = _run(words[1], words.Length > 2 ? words[2] : "", text => { lock (reply) if (open) reply.Append(text).Append('\n'); });
                lock (reply) { open = false; if (!string.IsNullOrEmpty(result)) reply.Append(result).Append('\n'); }
                done.SetResult(0);
            }
            catch (Exception ex)
            {
                // UserException is an expected failure: its message is enough.
                lock (reply) { open = false; reply.Append("ERROR: ").Append(ex.GetType().Name == "UserException" ? ex.Message : ex.ToString()).Append('\n'); }
                done.SetResult(1);
            }
            finally { _running = false; }
        }));
        return done.Task;
    }
}
#endif
