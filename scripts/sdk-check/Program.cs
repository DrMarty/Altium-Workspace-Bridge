// sdk-check <extension build folder> <Altium's System folder>
// Prints, sorted, every Altium SDK member the built extension uses, as this Altium declares it: "MISSING" when it does not.
// Interfaces and enums also get a fingerprint of their identity and order, which the compiler bakes into the extension.
using System;
using System.Collections.Generic;
using System.Collections.Immutable;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Reflection.Metadata;
using System.Reflection.PortableExecutable;
using System.Security.Cryptography;
using System.Text;

var sdk = new Dictionary<string, (MetadataReader Reader, TypeDefinition Type)>();
var keep = new List<PEReader>();
MetadataReader Open(string path)
{
    var pe = new PEReader(new MemoryStream(File.ReadAllBytes(path)));
    keep.Add(pe);
    return pe.HasMetadata ? pe.GetMetadataReader() : null;
}
foreach (string path in Directory.GetFiles(args[1], "Altium.SDK*.dll"))
{
    if (Open(path) is not { } r) continue;
    foreach (var h in r.TypeDefinitions) { var t = r.GetTypeDefinition(h); sdk.TryAdd(Names.Full(r, h), (r, t)); }
}
if (sdk.Count == 0) { Console.Error.WriteLine("ERROR: no Altium.SDK*.dll in " + args[1]); return 2; }

var lines = new SortedSet<string>(StringComparer.Ordinal);
foreach (string path in Directory.GetFiles(args[0], "AdomWorkspace*.dll"))
{
    var r = Open(path);
    foreach (var h in r.TypeReferences)
    {
        if (!Names.FromSdk(r, h)) continue;
        string name = Names.Full(r, h);
        if (!sdk.TryGetValue(name, out var found)) { lines.Add("type " + name + " MISSING"); continue; }
        lines.Add("type " + name + " " + Print(found.Reader, found.Type));
    }
    foreach (var h in r.MemberReferences)
    {
        var m = r.GetMemberReference(h);
        if (m.Parent.Kind != HandleKind.TypeReference || !Names.FromSdk(r, (TypeReferenceHandle)m.Parent)) continue;
        string type = Names.Full(r, (TypeReferenceHandle)m.Parent), member = r.GetString(m.Name);
        string wanted = m.GetKind() == MemberReferenceKind.Method ? Names.Method(m.DecodeMethodSignature(new Names(), null)) : m.DecodeFieldSignature(new Names(), null);
        lines.Add("member " + type + "." + member + " " + wanted + (Declares(type, member, wanted) ? "" : " MISSING"));
    }
}
foreach (string line in lines) Console.WriteLine(line);
return lines.Any(l => l.EndsWith(" MISSING")) ? 1 : 0;

bool Declares(string type, string member, string wanted)
{
    // Also looks in base types and inherited interfaces that belong to the SDK.
    if (!sdk.TryGetValue(type, out var t)) return false;
    var (r, d) = t;
    foreach (var h in d.GetMethods())
    {
        var m = r.GetMethodDefinition(h);
        if (r.GetString(m.Name) == member && Names.Method(m.DecodeSignature(new Names(), null)) == wanted) return true;
    }
    foreach (var h in d.GetFields())
    {
        var f = r.GetFieldDefinition(h);
        if (r.GetString(f.Name) == member && f.DecodeSignature(new Names(), null) == wanted) return true;
    }
    var parents = d.GetInterfaceImplementations().Select(i => r.GetInterfaceImplementation(i).Interface).Append(d.BaseType);
    return parents.Any(p => !p.IsNil && p.Kind != HandleKind.TypeSpecification && Declares(Names.Full(r, p), member, wanted));
}

string Print(MetadataReader r, TypeDefinition t)
{
    bool isInterface = t.Attributes.HasFlag(TypeAttributes.Interface);
    bool isEnum = !t.BaseType.IsNil && t.BaseType.Kind != HandleKind.TypeSpecification && Names.Full(r, t.BaseType) == "System.Enum";
    var all = new StringBuilder();
    if (isEnum)
        foreach (var h in t.GetFields())
        {
            var f = r.GetFieldDefinition(h);
            if (!f.GetDefaultValue().IsNil) all.Append(r.GetString(f.Name)).Append('=').Append(Convert.ToHexString(r.GetBlobBytes(r.GetConstant(f.GetDefaultValue()).Value))).Append(';');
        }
    else if (isInterface)
    {
        foreach (var h in t.GetCustomAttributes())
        {
            var a = r.GetCustomAttribute(h);
            if (a.Constructor.Kind == HandleKind.MemberReference && r.GetMemberReference((MemberReferenceHandle)a.Constructor).Parent is { Kind: HandleKind.TypeReference } p
                && Names.Full(r, p) == "System.Runtime.InteropServices.GuidAttribute") all.Append(Convert.ToHexString(r.GetBlobBytes(a.Value))).Append(';');
        }
        foreach (var h in t.GetMethods()) { var m = r.GetMethodDefinition(h); all.Append(r.GetString(m.Name)).Append(Names.Method(m.DecodeSignature(new Names(), null))).Append(';'); }
    }
    else return "class";
    return (isEnum ? "enum " : "interface ") + Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(all.ToString())))[..12];
}

sealed class Names : ISignatureTypeProvider<string, object>
{
    public static string Method(MethodSignature<string> s) => "(" + string.Join(",", s.ParameterTypes) + "):" + s.ReturnType;

    public static bool FromSdk(MetadataReader r, TypeReferenceHandle h)
    {
        var scope = r.GetTypeReference(h).ResolutionScope;
        if (scope.Kind == HandleKind.TypeReference) return FromSdk(r, (TypeReferenceHandle)scope);
        return scope.Kind == HandleKind.AssemblyReference && r.GetString(r.GetAssemblyReference((AssemblyReferenceHandle)scope).Name).StartsWith("Altium.SDK");
    }

    public static string Full(MetadataReader r, EntityHandle h)
    {
        if (h.Kind == HandleKind.TypeReference)
        {
            var t = r.GetTypeReference((TypeReferenceHandle)h);
            string own = r.GetString(t.Name);
            if (t.ResolutionScope.Kind == HandleKind.TypeReference) return Full(r, t.ResolutionScope) + "+" + own;
            return t.Namespace.IsNil ? own : r.GetString(t.Namespace) + "." + own;
        }
        var d = r.GetTypeDefinition((TypeDefinitionHandle)h);
        string name = r.GetString(d.Name);
        if (!d.GetDeclaringType().IsNil) return Full(r, d.GetDeclaringType()) + "+" + name;
        return d.Namespace.IsNil ? name : r.GetString(d.Namespace) + "." + name;
    }

    public string GetPrimitiveType(PrimitiveTypeCode c) => c.ToString();
    public string GetTypeFromDefinition(MetadataReader r, TypeDefinitionHandle h, byte k) => Full(r, h);
    public string GetTypeFromReference(MetadataReader r, TypeReferenceHandle h, byte k) => Full(r, h);
    public string GetTypeFromSpecification(MetadataReader r, object c, TypeSpecificationHandle h, byte k) => r.GetTypeSpecification(h).DecodeSignature(this, c);
    public string GetSZArrayType(string e) => e + "[]";
    public string GetArrayType(string e, ArrayShape s) => e + "[" + s.Rank + "]";
    public string GetByReferenceType(string e) => e + "&";
    public string GetPointerType(string e) => e + "*";
    public string GetPinnedType(string e) => e;
    public string GetModifiedType(string m, string e, bool required) => e;
    public string GetGenericInstantiation(string g, ImmutableArray<string> a) => g + "<" + string.Join(",", a) + ">";
    public string GetGenericMethodParameter(object c, int i) => "!!" + i;
    public string GetGenericTypeParameter(object c, int i) => "!" + i;
    public string GetFunctionPointerType(MethodSignature<string> s) => "fn" + Method(s);
}
