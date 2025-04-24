from flask import Flask, request, jsonify
from transformers import Qwen2_5_VLForConditionalGeneration, AutoProcessor
from qwen_vl_utils import process_vision_info
import torch
import base64
import io
from PIL import Image
# Initialize Flask app
app = Flask(__name__   )

# Load the model and processor
model = Qwen2_5_VLForConditionalGeneration.from_pretrained(
    "./model",
    torch_dtype=torch.float16,  
    device_map="auto",
 )
model.gradient_checkpointing_enable()
processor = AutoProcessor.from_pretrained("./model")
 

@app.route('/describe', methods=['POST'])
def describe_image():
     
        data = request.get_json()
        text = data.get('text')
        base64_image = data.get('image')  # Expecting "data:image;base64,..."

        # Validate text is provided
        if not text:
            return jsonify({"error": "text is required"}), 400

        # Prepare the message for the model
        messages = [
            {
                "role": "user",
                "content": []
            }
        ]

        # Process base64 image if provided
        if base64_image:
            # Remove data URI prefix (e.g., "data:image;base64,")
            if base64_image.startswith("data:image"):
                base64_string = base64_image.split(",")[1]
            else:
                base64_string = base64_image

            # Decode base64 to image
            image_data = base64.b64decode(base64_string)
            image = Image.open(io.BytesIO(image_data))
            messages[0]["content"].append({"type": "image", "image": image})

        # Add text
        messages[0]["content"].append({"type": "text", "text": text})

        # Process the input
        text_input = processor.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
        image_inputs, video_inputs = process_vision_info(messages)
        inputs = processor(
            text=[text_input],
            images=image_inputs,
            videos=video_inputs,
            padding=True,
            return_tensors="pt",
        )
        inputs = inputs.to("cuda")

        # Generate the output
        with torch.no_grad():
            generated_ids = model.generate(
                **inputs,
                max_new_tokens=128,
                num_beams=1,
                use_cache=True
            )
            generated_ids_trimmed = [
                out_ids[len(in_ids):] for in_ids, out_ids in zip(inputs.input_ids, generated_ids)
            ]
            output_text = processor.batch_decode(
                generated_ids_trimmed, skip_special_tokens=True, clean_up_tokenization_spaces=False
            )

        return jsonify({"response": output_text[0]})
 

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000)