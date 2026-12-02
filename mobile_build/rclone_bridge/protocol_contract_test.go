// TEST_STAGE = TestStage.SMOKE

// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

package main

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"image/png"
	"io"
	"os"
	"path/filepath"
	"reflect"
	"strconv"
	"testing"
	"time"

	"github.com/rclone/rclone/fs/object"
	"github.com/yeka/zip"
)

type protocolCase struct {
	Name    string         `json:"name"`
	Action  string         `json:"action"`
	Request map[string]any `json:"request"`
	Reply   string         `json:"reply"`
	Setup   string         `json:"setup"`
}

type protocolFixture struct {
	Schema  int                       `json:"schema"`
	Actions []string                  `json:"actions"`
	Cases   []protocolCase            `json:"cases"`
	Replies map[string]map[string]any `json:"replies"`
	Limits  struct {
		Default   int `json:"default"`
		Overrides map[string]struct {
			Python     int    `json:"python"`
			Native     int    `json:"native"`
			Difference string `json:"difference"`
		} `json:"overrides"`
	} `json:"request_limits"`
}

func readProtocolFixture(t *testing.T) protocolFixture {
	t.Helper()
	data, err := os.ReadFile("protocol_contract.json")
	if err != nil {
		t.Fatal(err)
	}
	var fixture protocolFixture
	if err := json.Unmarshal(data, &fixture); err != nil {
		t.Fatal(err)
	}
	if fixture.Schema != 1 {
		t.Fatal("unsupported fixture schema")
	}
	return fixture
}

func TestSharedProtocolActions(t *testing.T) {
	fixture := readProtocolFixture(t)
	handled := map[string]bool{}
	add := func(expr ast.Expr) {
		if literal, ok := expr.(*ast.BasicLit); ok && literal.Kind == token.STRING {
			value, err := strconv.Unquote(literal.Value)
			if err == nil {
				handled[value] = true
			}
		}
	}
	for _, filename := range []string{"protocol.go", "requests.go"} {
		tree, err := parser.ParseFile(token.NewFileSet(), filename, nil, 0)
		if err != nil {
			t.Fatal(err)
		}
		for _, decl := range tree.Decls {
			function, ok := decl.(*ast.FuncDecl)
			if !ok || (function.Name.Name != "dispatch" && function.Name.Name != "executeRequest") {
				continue
			}
			ast.Inspect(function.Body, func(node ast.Node) bool {
				switch node := node.(type) {
				case *ast.SwitchStmt:
					if tag, ok := node.Tag.(*ast.Ident); ok && tag.Name == "action" {
						for _, item := range node.Body.List {
							for _, expr := range item.(*ast.CaseClause).List {
								add(expr)
							}
						}
					}
				case *ast.BinaryExpr:
					if left, ok := node.X.(*ast.Ident); ok && left.Name == "action" && node.Op == token.EQL {
						add(node.Y)
					}
				}
				return true
			})
		}
	}
	for _, action := range fixture.Actions {
		if !handled[action] {
			t.Errorf("fixture action is not handled: %s", action)
		}
		delete(handled, action)
	}
	if len(handled) != 0 {
		t.Errorf("native actions missing from fixture: %v", handled)
	}
}

func TestSharedProtocolContract(t *testing.T) {
	fixture := readProtocolFixture(t)
	preview := fixture.Replies["thumbnail"]["result"].(map[string]any)["data"].(string)
	imageData, err := base64.StdEncoding.DecodeString(preview)
	if err != nil {
		t.Fatal(err)
	}
	for _, item := range fixture.Cases {
		t.Run(item.Name, func(t *testing.T) {
			clearSession()
			t.Cleanup(clearSession)
			want := fixture.Replies[item.Reply]
			if want == nil {
				t.Fatalf("unknown fixture reply %q", item.Reply)
			}
			prepareProtocolRequest(t, item, imageData)
			input := checkProtocolRequestFields(t, item)

			epoch := credentialEpoch
			reply := protocolReply(t, item, input)
			checkProtocolShape(t, "reply", reply, want)
			if reply["error_code"] != want["error_code"] {
				t.Errorf("error_code = %v, want %v", reply["error_code"], want["error_code"])
			}
			if _, shouldPublish := want["credential_state"]; shouldPublish {
				epoch++
				state, _ := reply["credential_state"].(map[string]any)
				if state["epoch"] != float64(epoch) {
					t.Error("published credential epoch does not match the native commit")
				}
			}
			if credentialEpoch != epoch {
				t.Error("unexpected change to the native credential epoch")
			}
			switch item.Action {
			case "import", "add_smb", "unprotect_package":
				if want["ok"] == true && !reflect.DeepEqual(reply["result"], want["result"]) {
					t.Error("result differs from the fixture")
				}
			}
			if item.Reply == "thumbnail" && reply["ok"] == true {
				result, _ := reply["result"].(map[string]any)
				encoded, _ := result["data"].(string)
				data, err := base64.StdEncoding.DecodeString(encoded)
				if err != nil {
					t.Fatal(err)
				}
				thumbnail, err := png.Decode(bytes.NewReader(data))
				if err != nil {
					t.Fatal(err)
				}
				width, height := int(item.Request["width"].(float64)), int(item.Request["height"].(float64))
				bounds := thumbnail.Bounds()
				if bounds.Dx() != width || bounds.Dy() != height {
					t.Errorf("thumbnail dimensions %dx%d, want %dx%d", bounds.Dx(), bounds.Dy(), width, height)
				}
			}
		})
	}
}

func checkProtocolRequestFields(t *testing.T, item protocolCase) string {
	t.Helper()
	input, err := json.Marshal(item.Request)
	if err != nil {
		t.Fatal(err)
	}
	request, err := decodeRequest(item.Action, string(input))
	if err != nil {
		t.Fatal(err)
	}
	encoded, err := json.Marshal(request)
	if err != nil {
		t.Fatal(err)
	}
	var fields map[string]any
	if err := json.Unmarshal(encoded, &fields); err != nil {
		t.Fatal(err)
	}
	for key, value := range item.Request {
		if !reflect.DeepEqual(fields[key], value) {
			t.Errorf("request field %q changed during native decoding", key)
		}
	}
	return string(input)
}

// Reply examples pin field names and JSON types. Values such as digests,
// ciphertext, epochs and error messages can vary without a wire change.
func checkProtocolShape(t *testing.T, path string, actual, example any) {
	t.Helper()
	if reflect.TypeOf(actual) != reflect.TypeOf(example) {
		t.Errorf("%s: got %T, want %T", path, actual, example)
		return
	}
	switch example := example.(type) {
	case map[string]any:
		got := actual.(map[string]any)
		if len(got) != len(example) {
			t.Errorf("%s: got %d fields, want %d", path, len(got), len(example))
		}
		for key, value := range example {
			field, exists := got[key]
			if !exists {
				t.Errorf("%s.%s is missing", path, key)
				continue
			}
			checkProtocolShape(t, path+"."+key, field, value)
		}
	case []any:
		got := actual.([]any)
		if len(got) != len(example) {
			t.Errorf("%s: got %d items, want %d", path, len(got), len(example))
			return
		}
		for i, value := range example {
			checkProtocolShape(t, fmt.Sprintf("%s[%d]", path, i), got[i], value)
		}
	default:
		if leaf, ok := example.(bool); ok && leaf != actual {
			t.Errorf("%s: got %v, want %v", path, actual, leaf)
		}
	}
}

func prepareProtocolRequest(t *testing.T, item protocolCase, preview []byte) {
	t.Helper()
	const password = "synthetic-inner-password"
	switch item.Setup {
	case "", "busy", "encode_error":
		return
	case "credential_zip":
		zipBytes, err := os.ReadFile(item.Request["package"].(string))
		if err != nil {
			t.Fatal(err)
		}
		item.Request["package"] = base64.StdEncoding.EncodeToString(zipBytes)
	case "vault":
		item.Request["path"] = filepath.Join(t.TempDir(), filepath.Base(item.Request["path"].(string)))
	case "file":
		item.Request["fd"] = protocolImageFile(t, bytes.NewReader(preview))
	case "localcrypt":
		if _, err := importPackage(cryptPackage(t, "Cloud:contract-preview"), ""); err != nil {
			t.Fatal(err)
		}
		cipher, _, _, identity, err := cryptConnection(item.Request["remote"].(string))
		if err != nil {
			t.Fatal(err)
		}
		archive := protocolPreviewArchive(t, preview, item.Request["member"].(string), password)
		reader, err := cipher.EncryptData(bytes.NewReader(archive))
		if err != nil {
			t.Fatal(err)
		}
		item.Request["fd"] = protocolImageFile(t, reader)
		item.Request["path"] = cipher.EncryptFileName(item.Request["path"].(string))
		if item.Request["identity"] == exampleCipherIdentity {
			item.Request["identity"] = identity
		}
	case "remote_archive":
		const name = "Fixture"
		if _, err := importPackage(multiPackage(t, name, "memory", ""), ""); err != nil {
			t.Fatal(err)
		}
		ctx := context.Background()
		backend, err := remote(ctx, name)
		if err != nil {
			t.Fatal(err)
		}
		data := protocolPreviewArchive(t, preview, "cover.png", password)
		path := item.Request["path"].(string)
		info := object.NewStaticObjectInfo(path, time.Now(), int64(len(data)), true, nil, backend)
		if _, err := backend.Put(ctx, bytes.NewReader(data), info); err != nil {
			t.Fatal(err)
		}
	default:
		t.Fatalf("unknown native fixture setup %q", item.Setup)
	}
}

const exampleCipherIdentity = "1111111111111111111111111111111111111111111111111111111111111111"

func protocolImageFile(t *testing.T, reader io.Reader) float64 {
	t.Helper()
	file, err := os.CreateTemp(t.TempDir(), "preview")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { file.Close() })
	if _, err := io.Copy(file, reader); err != nil {
		t.Fatal(err)
	}
	return float64(file.Fd())
}

func protocolPreviewArchive(t *testing.T, preview []byte, name, password string) []byte {
	t.Helper()
	var buffer bytes.Buffer
	archive := zip.NewWriter(&buffer)
	member, err := archive.Encrypt(name, password, zip.AES256Encryption)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := member.Write(preview); err != nil {
		t.Fatal(err)
	}
	if err := archive.Close(); err != nil {
		t.Fatal(err)
	}
	return buffer.Bytes()
}

func protocolReply(t *testing.T, item protocolCase, input string) map[string]any {
	t.Helper()
	var raw string
	switch item.Setup {
	case "busy":
		_, finish := scopedOperation("mirror_sync")
		done := make(chan string, 1)
		go func() { done <- dispatch(item.Action, input) }()
		select {
		case raw = <-done:
			finish()
		case <-time.After(time.Second):
			finish()
			<-done
			t.Fatal("credential load queued behind a transfer")
		}
	case "encode_error":
		failures := map[string]error{
			"download_range": downloadRangeUnavailable,
			"remote_stat":    remoteFileNotFound,
		}
		if failures[item.Action] == nil {
			t.Fatalf("unknown failure fixture for %q", item.Action)
		}
		raw = encodeReply(item.Action, nil, failures[item.Action])
	default:
		raw = dispatch(item.Action, input)
	}
	var reply map[string]any
	if err := json.Unmarshal([]byte(raw), &reply); err != nil {
		t.Fatal(err)
	}
	return reply
}

func TestSharedRequestLimits(t *testing.T) {
	fixture := readProtocolFixture(t)
	if fixture.Limits.Default <= 0 {
		t.Fatal("request limit fixture has no shared default")
	}
	for _, action := range fixture.Actions {
		native := fixture.Limits.Default
		if item, exists := fixture.Limits.Overrides[action]; exists {
			native = item.Native
			if (item.Python != item.Native) != (item.Difference != "") {
				t.Errorf("%s: only differing limits should have a rationale", action)
			}
		}
		if actual := requestLimit(action); actual != native {
			t.Errorf("%s: limit %d, want %d", action, actual, native)
		}
	}
}
